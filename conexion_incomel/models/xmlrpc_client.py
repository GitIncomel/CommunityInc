"""Cliente XML-RPC mínimo (sin dependencias de Odoo, fácil de probar).

Nunca registra ni devuelve la API Key en mensajes de error.
"""
import http.client
import xmlrpc.client

from . import mapeo

TIMEOUT = 30


class _TimeoutMixin:
    _timeout = TIMEOUT

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn


class _HttpTransport(_TimeoutMixin, xmlrpc.client.Transport):
    pass


class _HttpsTransport(_TimeoutMixin, xmlrpc.client.SafeTransport):
    pass


def normalizar_url(url):
    url = (url or '').strip().rstrip('/')
    if not url.lower().startswith(('http://', 'https://')):
        raise ValueError('La URL debe empezar por http:// o https://')
    return url


def _proxy(url, endpoint, timeout=TIMEOUT):
    transport = _HttpsTransport() if url.lower().startswith('https') else _HttpTransport()
    transport._timeout = timeout
    return xmlrpc.client.ServerProxy(
        '%s/xmlrpc/2/%s' % (url, endpoint), transport=transport, allow_none=True)


class ConexionRemota:
    def __init__(self, url, db, username, api_key, timeout=TIMEOUT):
        self.url = normalizar_url(url)
        self.db = db
        self.username = username
        self._key = api_key
        self.timeout = timeout
        self.uid = None
        self._models = None

    def autenticar(self):
        common = _proxy(self.url, 'common', self.timeout)
        uid = common.authenticate(self.db, self.username, self._key, {})
        if not uid:
            raise ValueError('Usuario, API Key o base de datos incorrectos.')
        self.uid = uid
        self._models = _proxy(self.url, 'object', self.timeout)
        return uid

    def execute(self, model, method, *args, **kwargs):
        if not self.uid:
            self.autenticar()
        return self._models.execute_kw(
            self.db, self.uid, self._key, model, method, list(args), kwargs)

    def campos_descargables(self, model):
        """Campos almacenados, sin binarios ni one2many."""
        info = self.execute(model, 'fields_get', attributes=['type', 'store'])
        return sorted(
            n for n, d in info.items()
            if d.get('store', True) and d.get('type') not in ('binary', 'one2many'))

    def idiomas_activos(self):
        """Códigos de idioma activos en el remoto (solo lectura). [] si no se pudo consultar."""
        try:
            filas = self.execute('res.lang', 'search_read', [('active', '=', True)],
                                 fields=['code'], limit=100)
            return [f['code'] for f in filas if isinstance(f, dict) and f.get('code')]
        except Exception:  # noqa: BLE001 - la descarga sigue con el idioma configurado
            return []

    def descargar(self, model, domain, lang=None, configurados=None, limite=None, extras=None):
        """Descarga los registros. Con `lang` los nombres vienen traducidos a ese idioma.

        Para los modelos de mapeo.MAPEOS agrega a cada registro la clave `__incomel__` con los
        campos personalizados ya resueltos ({campo_local: valor}). `configurados` son los
        nombres remotos fijados por el administrador ({campo_local: nombre_remoto}).
        """
        contexto = {'lang': lang} if lang else {}
        info = self.execute(
            model, 'fields_get', attributes=['type', 'store', 'string', 'selection'],
            context=contexto)
        campos = sorted(
            n for n, d in info.items()
            if d.get('store', True) and d.get('type') not in ('binary', 'one2many'))
        resueltos = {}
        for local, etiquetas, candidatos, tipos in mapeo.MAPEOS.get(model, ()):
            nombre = mapeo.resolver_campo(
                info, (configurados or {}).get(local, ''), candidatos, etiquetas, tipos)
            if not nombre:
                alterno = mapeo.FALLBACK_REMOTO.get(local)
                if alterno in info and info[alterno].get('type') in (tipos or (info[alterno].get('type'),)):
                    nombre = alterno
            if nombre:
                resueltos[local] = nombre
                if nombre not in campos:
                    campos.append(nombre)   # p. ej. la lista de precios no es almacenada
        explicitos = list(mapeo.CAMPOS_PLANTILLA_PRODUCTO) if model == 'product.template' else []
        if model == 'res.partner':
            explicitos += list(mapeo.CAMPOS_CONTACTO_EXPLICITOS)   # idioma, tipo, empresa...
        for nombre in explicitos + list(extras or ()):
            if nombre in info and nombre not in campos and \
                    info[nombre].get('type') not in ('binary', 'one2many'):
                campos.append(nombre)
        extra = {'limit': limite} if limite else {}
        filas = self.execute(model, 'search_read', domain or [], fields=campos,
                             context=contexto, **extra)
        if model == 'product.product':
            # La variante solo tiene almacenados barcode/default_code/...; nombre, precio,
            # categoría, UdM y los campos de Incomel viven en la plantilla: se leen de ahí.
            self._fusionar_plantillas(filas, lang, configurados, extras)
        etiquetas = self._etiquetas_contacto(model, filas, info, contexto)
        if resueltos or etiquetas:
            monedas = self._monedas_listas(filas, resueltos, info, contexto)
            for fila in filas:
                extra = {local: mapeo.convertir_valor(fila.get(nombre), info.get(nombre))
                         for local, nombre in resueltos.items()}
                lista = extra.get('property_product_pricelist')
                if lista and lista in monedas:
                    extra[mapeo.CLAVE_MONEDA_LISTA] = monedas[lista]
                if fila.get('id') in etiquetas:
                    extra[mapeo.CLAVE_ETIQUETAS] = etiquetas[fila['id']]
                fila[mapeo.CLAVE_MAPEADO] = extra
        return filas

    def _fusionar_plantillas(self, filas, lang, configurados, extras):
        """Completa cada variante con los datos de su plantilla (nombre, precio, categoría, UdM,
        campos de Incomel...). Los datos propios de la variante (código de barras, referencia,
        id) tienen prioridad; en `__incomel__` un valor vacío de la variante no pisa el de la
        plantilla."""
        ids = sorted({f['product_tmpl_id'][0] for f in filas
                      if isinstance(f.get('product_tmpl_id'), (list, tuple)) and f['product_tmpl_id']})
        if not ids:
            return
        plantillas = {p['id']: p for p in self.descargar(
            'product.template', [('id', 'in', ids)], lang=lang, configurados=configurados,
            extras=extras)}
        for fila in filas:
            tmpl = plantillas.get((fila.get('product_tmpl_id') or [None])[0])
            if not tmpl:
                continue
            propio = dict(fila)
            mapa = dict(tmpl.get(mapeo.CLAVE_MAPEADO) or {})
            for clave, valor in (propio.get(mapeo.CLAVE_MAPEADO) or {}).items():
                if valor or clave not in mapa:
                    mapa[clave] = valor
            for clave, valor in tmpl.items():
                if clave not in ('id', mapeo.CLAVE_MAPEADO):
                    fila.setdefault(clave, valor)
            for clave, valor in propio.items():
                if clave == mapeo.CLAVE_MAPEADO:
                    continue
                if valor not in (False, None, '') or clave not in fila:
                    fila[clave] = valor
            if mapa:
                fila[mapeo.CLAVE_MAPEADO] = mapa

    def _etiquetas_contacto(self, model, filas, info, contexto):
        """{id de contacto: [nombres de etiquetas]} (en el idioma pedido). Solo res.partner."""
        if model != 'res.partner' or 'category_id' not in info:
            return {}
        ids = sorted({i for f in filas for i in (f.get('category_id') or [])})
        if not ids:
            return {}
        try:
            cats = self.execute('res.partner.category', 'read', ids, fields=['name'],
                                context=contexto)
            nombres = {c['id']: c['name'] for c in cats if isinstance(c, dict)}
        except Exception:  # noqa: BLE001 - las etiquetas son opcionales
            return {}
        return {f['id']: [nombres[i] for i in f.get('category_id') or [] if i in nombres]
                for f in filas if f.get('id') is not None}

    def _monedas_listas(self, filas, resueltos, info, contexto):
        """{nombre de lista: nombre de moneda} de las listas de precios descargadas."""
        nombre_campo = resueltos.get('property_product_pricelist')
        if not nombre_campo:
            return {}
        ids = sorted({f[nombre_campo][0] for f in filas
                      if isinstance(f.get(nombre_campo), (list, tuple)) and f[nombre_campo]})
        if not ids:
            return {}
        try:
            listas = self.execute('product.pricelist', 'read', ids, fields=['name', 'currency_id'],
                                  context=contexto)
            return {l['name']: l['currency_id'][1] for l in listas
                    if isinstance(l, dict) and l.get('currency_id')}
        except Exception:  # noqa: BLE001 - la moneda es opcional
            return {}


def mensaje_error(exc):
    """Mensaje legible en español, sin datos sensibles."""
    if isinstance(exc, xmlrpc.client.Fault):
        ultima = ((exc.faultString or '').strip().splitlines() or [''])[-1]
        return 'El sistema remoto respondió con un error: %s' % ultima
    if isinstance(exc, xmlrpc.client.ProtocolError):
        return 'Error de protocolo (%s %s). Revise la URL.' % (exc.errcode, exc.errmsg)
    if isinstance(exc, (TimeoutError, OSError, http.client.HTTPException)):
        return 'No se pudo conectar con el sistema remoto: %s' % exc
    return str(exc)
