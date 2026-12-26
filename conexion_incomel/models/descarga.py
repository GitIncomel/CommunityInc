import base64
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from . import mapeo
from .xmlrpc_client import mensaje_error

_logger = logging.getLogger(__name__)

# Campos que nunca se cargan aunque vengan en el JSON.
CAMPOS_IGNORADOS = {
    'id', 'create_uid', 'create_date', 'write_uid', 'write_date',
    '__last_update', 'display_name',
    # La variante nunca se enlaza a una plantilla local por nombre: se crea/usa la suya.
    'product_tmpl_id', 'product_variant_ids', 'product_variant_id',
}


# Clave de coincidencia por modelo para detectar duplicados al cargar: lista de campos en
# orden de preferencia; se usa el primero que traiga valor en el registro remoto.
CLAVES_COINCIDENCIA = {
    'product.product': ('barcode', 'default_code'),
    'product.template': ('barcode', 'default_code'),
    'res.partner': ('vat',),
    'product.pricelist': ('name',),
}


class DescargaIncomel(models.Model):
    _name = 'conexion.incomel.descarga'
    _description = 'Descarga de información'
    _order = 'id desc'
    _rec_name = 'name'

    name = fields.Char(string='Nombre', required=True)
    conexion_id = fields.Many2one(
        'conexion.incomel.conexion', string='Conexión', required=True, ondelete='restrict')
    model_id = fields.Many2one('ir.model', string='Modelo', ondelete='cascade')
    # Nombre técnico del modelo elegido: el widget de dominio lo usa para mostrar sus campos.
    model_name = fields.Char(related='model_id.model', string='Nombre técnico del modelo',
                             readonly=True)
    domain = fields.Char(string='Dominio', default='[]')
    state = fields.Selection(
        [('borrador', 'Borrador'), ('fallida', 'Conexión Fallida'),
         ('obtenido', 'Datos obtenidos'), ('cargado', 'Datos cargados')],
        string='Estado', default='borrador', required=True, copy=False)
    fecha_descarga = fields.Datetime(string='Fecha de descarga', copy=False)
    # Archivo JSON con los datos descargados (v1.2.0: antes era un campo de texto).
    resultado = fields.Binary(string='Resultado', copy=False, attachment=True)
    resultado_nombre = fields.Char(string='Nombre del archivo', copy=False)
    resultado_resumen = fields.Char(
        string='Resumen', copy=False, readonly=True,
        help='Cantidad de registros descargados o, si falló, el motivo del error.')
    omitir_no_visibles_crm = fields.Boolean(
        string='Omitir no visibles para CRM', default=False,
        help='Si está marcada, al descargar se agrega al dominio que el campo de visibilidad '
             'CRM indicado en este registro sea Falso.')
    campo_visibilidad_crm = fields.Char(
        string='Campo de visibilidad CRM (remoto)', default='x_studio_visible_crmc',
        help='Nombre técnico del campo del modelo remoto que indica si el registro es visible '
             'para el CRM. Cada descarga (modelo) puede usar un campo distinto. Se usa con '
             '«Omitir no visibles para CRM»: se agrega al dominio que este campo sea Falso.')
    descarga_recurrente = fields.Boolean(
        string='¿Descarga recurrente?', default=False,
        help='Si está marcada, la acción programada «Descarga recurrente» descarga y carga '
             'la información de este registro cada vez que se ejecuta.')

    @api.onchange('model_id')
    def _onchange_model_id(self):
        # El dominio anterior pertenece a otro modelo: se reinicia.
        self.domain = '[]'

    # ------------------------------------------------------------------ descarga
    def _dominio_lista(self):
        self.ensure_one()
        from ast import literal_eval
        try:
            dom = literal_eval(self.domain or '[]')
        except (ValueError, SyntaxError) as exc:
            raise UserError('El dominio no es válido.') from exc
        if not isinstance(dom, (list, tuple)):
            raise UserError('El dominio no es válido.')
        return list(dom)

    def _dominio_descarga(self):
        """Dominio efectivo: el del registro, más «campo = Falso» si se omiten los no visibles."""
        self.ensure_one()
        dom = self._dominio_lista()
        if self.omitir_no_visibles_crm:
            campo = (self.campo_visibilidad_crm or '').strip()
            if not campo:
                raise UserError(
                    'Para omitir los registros no visibles para CRM, indique el nombre del campo '
                    'de visibilidad en la descarga «%s» (campo «Campo de visibilidad CRM (remoto)»).'
                    % self.name)
            dom.append((campo, '=', False))
        return dom

    def _guardar_error(self, mensaje):
        """Estado fallido: el error va al resumen y se descarta el archivo anterior."""
        self.write({'resultado': False, 'resultado_nombre': False,
                    'resultado_resumen': mensaje, 'state': 'fallida'})

    def _descargar(self):
        """Descarga los datos del remoto y actualiza estado/resultado. Devuelve True si salió bien."""
        self.ensure_one()
        if not self.model_id:
            raise UserError('Seleccione el modelo a descargar.')
        dom = self._dominio_descarga()
        try:
            remoto = self.conexion_id._cliente_remoto()
            lang = self.conexion_id._idioma_efectivo(remoto)
            datos = remoto.descargar(
                self.model_id.model, dom, lang=lang or None,
                configurados=self.conexion_id._campos_remotos_configurados(self.model_id.model),
                extras=self.conexion_id._campos_remotos_extra(self.model_id.model))
            contenido = json.dumps(datos, ensure_ascii=False).encode('utf-8')
            self.write({
                'resultado': base64.b64encode(contenido),
                'resultado_nombre': 'resultado.json',
                'resultado_resumen': '%s registros descargados.' % len(datos),
                'state': 'obtenido',
                'fecha_descarga': fields.Datetime.now(),
            })
            return True
        except Exception as exc:  # noqa: BLE001
            _logger.info('Descarga INCOMEL %s fallida: %s', self.id, type(exc).__name__)
            self._guardar_error(mensaje_error(exc))
            return False

    def action_descargar(self):
        self.ensure_one()
        if self.state not in ('borrador', 'fallida', 'obtenido'):
            raise UserError('Solo se puede obtener la información en estado Borrador, '
                            'Conexión Fallida o Datos obtenidos.')
        self._descargar()
        return True

    def action_reconsultar(self):
        """Desde «Datos cargados»: vuelve a Borrador y ejecuta de nuevo la obtención de datos."""
        self.ensure_one()
        if self.state != 'cargado':
            raise UserError('Solo se puede volver a consultar desde el estado Datos cargados.')
        self.write({'state': 'borrador'})
        self.action_descargar()
        return True

    # --------------------------------------------------------------------- carga
    @api.model
    def _adaptar_version(self, modelo_nombre, registro):
        """Adapta un registro de un Odoo remoto más antiguo (17) a los campos de Odoo 19.

        Devuelve una copia. Los campos que no existen aquí se ignoran más adelante.
        """
        registro = dict(registro)
        if modelo_nombre in ('product.template', 'product.product'):
            # v17: type/detailed_type = consu|service|product. v19: type = consu|service|combo
            # y «product» pasó a ser type=consu + is_storable (inventario).
            tipo = registro.pop('detailed_type', None) or registro.get('type')
            if tipo == 'product':
                registro['type'] = 'consu'
                registro['is_storable'] = True
            elif tipo in ('consu', 'service', 'combo'):
                registro['type'] = tipo
            else:
                registro.pop('type', None)
            # uom_po_id (UdM de compra) no existe en Odoo 19: si aquí no hay ese campo se ignora
            # sola más adelante; si existe, se copia.
        return registro

    def _preparar_valores(self, registro, modelo, avisos):
        """Convierte un registro remoto en valores de create() locales."""
        registro = self._adaptar_version(modelo._name, registro)
        campos = modelo._fields
        vals = {}
        for nombre, valor in registro.items():
            campo = campos.get(nombre)
            if nombre in CAMPOS_IGNORADOS or campo is None:
                continue
            if modelo._name == 'res.partner' and nombre == 'parent_id':
                continue  # la empresa del contacto se asigna en una segunda pasada (sin ciclos)
            if modelo._name == 'res.partner' and nombre == 'lang':
                codigo = self._idioma_local(valor, avisos)
                if codigo:
                    vals['lang'] = codigo
                continue
            # Los campos heredados de la plantilla (product.product: nombre, precio, categoría,
            # UdM, campos de Incomel) no son almacenados ni «normales» pero SÍ se pueden escribir.
            heredado = bool(getattr(campo, 'inherited', False))
            if campo.type in ('binary', 'one2many', 'many2many', 'properties'):
                continue
            if not heredado and (not campo.store or campo.compute or campo.readonly):
                continue
            if heredado and campo.readonly:
                continue
            if campo.type == 'many2one':
                if not valor:
                    continue
                nombre_rel = valor[1] if isinstance(valor, (list, tuple)) and len(valor) > 1 else None
                encontrado = False
                if nombre_rel and campo.comodel_name == 'product.category':
                    vals[nombre] = self._categoria_por_ruta(nombre_rel).id
                    continue
                if nombre_rel:
                    res = self.env[campo.comodel_name].name_search(
                        nombre_rel, operator='=', limit=1)
                    if res:
                        vals[nombre] = res[0][0]
                        encontrado = True
                if not encontrado:
                    avisos.add('%s: no se encontró «%s»' % (campo.string, nombre_rel))
                continue
            if campo.type == 'selection' and valor not in (False, None, ''):
                try:
                    permitidos = {k for k, _v in campo._description_selection(self.env)}
                except Exception:  # noqa: BLE001
                    permitidos = None
                if permitidos is not None and valor not in permitidos:
                    avisos.add('%s: valor «%s» no válido aquí, se omitió' % (campo.string, valor))
                    continue
            if campo.type != 'boolean' and (valor is False or valor is None or valor == ''):
                continue  # un valor remoto vacío nunca pisa el dato local
            vals[nombre] = valor
        vals.update(self._valores_mapeados(modelo, registro, avisos))
        return vals

    def _idioma_local(self, codigo, avisos):
        """Idioma local para el código remoto («es_GT»): el mismo si está activo aquí; si no, el
        español activo más cercano. Nunca se deja en inglés un contacto que en el remoto está en
        español. Con el parámetro `conexion_incomel.activar_idiomas` = 1 se activa el idioma si
        existe pero está desactivado (carga sus traducciones; por defecto no se hace)."""
        codigo = (codigo or '').strip() if isinstance(codigo, str) else ''
        if not codigo:
            return False
        Lang = self.env['res.lang'].with_context(active_test=False)
        activos = set(Lang.search([('active', '=', True)]).mapped('code'))
        if codigo in activos:
            return codigo
        param = self.env['ir.config_parameter'].sudo().get_param('conexion_incomel.activar_idiomas')
        if param and param.strip().lower() in ('1', 'true', 'si', 'sí') and \
                Lang.search([('code', '=', codigo), ('active', '=', False)], limit=1):
            try:
                with self.env.cr.savepoint():
                    Lang._activate_lang(codigo)
                return codigo
            except Exception as exc:  # noqa: BLE001
                _logger.info('No se pudo activar el idioma %s: %s', codigo, type(exc).__name__)
        local = mapeo.idioma_local_para(codigo, activos)
        if local:
            avisos.add('Idioma «%s» no está activo aquí; se usó «%s» (active el idioma para '
                       'conservar el original)' % (codigo, local))
            return local
        avisos.add('Idioma «%s»: no hay un idioma equivalente activo, se omitió' % codigo)
        return False

    def _categoria_por_ruta(self, ruta):
        """Categoría de producto por nombre completo («A / B / C»); crea las que falten."""
        Categoria = self.env['product.category'].with_context(active_test=False)
        padre = Categoria.browse()
        for parte in [p.strip() for p in ruta.split('/') if p.strip()]:
            actual = Categoria.search(
                [('name', '=', parte), ('parent_id', '=', padre.id or False)], order='id', limit=1)
            if not actual:
                actual = Categoria.create({'name': parte, 'parent_id': padre.id or False})
            padre = actual
        return padre

    def _valores_mapeados(self, modelo, registro, avisos):
        """Valores de los campos locales «Incomel» (producto/contacto) ya resueltos al descargar.

        Los vacíos no pisan el dato local (salvo casillas). Almacén de venta: se busca por
        código y luego por nombre; si no existe, se omite con aviso.
        """
        extra = registro.get(mapeo.CLAVE_MAPEADO) or {}
        vals = {}
        for local, *_resto in mapeo.MAPEOS.get(modelo._name, ()):
            if local == 'property_product_pricelist' or local not in extra:
                continue
            campo = modelo._fields.get(local)
            valor = extra[local]
            if campo is None:
                continue
            if campo.type == 'boolean':
                vals[local] = bool(valor)
                continue
            if not valor:
                continue
            if campo.type == 'many2one':
                encontrado = self._buscar_relacionado(campo.comodel_name, valor)
                if encontrado:
                    vals[local] = encontrado.id
                else:
                    avisos.add('%s: no se encontró «%s»' % (campo.string, valor))
            elif campo.type == 'date':
                fecha = str(valor)[:10]
                try:
                    fields.Date.to_date(fecha)
                    vals[local] = fecha
                except (ValueError, TypeError):
                    avisos.add('%s: fecha «%s» no válida, se omitió' % (campo.string, valor))
            else:
                vals[local] = valor
        if modelo._name == 'res.partner':
            vals.update(self._valores_etiquetas(registro, avisos))
        return vals

    def _buscar_relacionado(self, comodelo, nombre):
        """Registro local por código y luego por nombre exacto (ambos opcionales)."""
        modelo = self.env[comodelo].with_context(active_test=False)
        dominios = []
        if 'code' in modelo._fields:
            dominios.append([('code', '=', nombre)])
        if modelo._rec_name:
            dominios.append([(modelo._rec_name, '=', nombre)])
        for dom in dominios:
            res = modelo.search(dom, limit=1)
            if res:
                return res
        return modelo.browse()

    def _valores_etiquetas(self, registro, avisos):
        """Etiquetas del contacto (category_id): se enlazan por nombre; las que no existen se
        omiten con aviso (no se crean). Solo agrega etiquetas, nunca quita las locales."""
        nombres = (registro.get(mapeo.CLAVE_MAPEADO) or {}).get(mapeo.CLAVE_ETIQUETAS) or []
        ids = []
        for nombre in nombres:
            res = self.env['res.partner.category'].with_context(active_test=False).search(
                [('name', '=', nombre)], limit=1)
            if res:
                ids.append(res.id)
            else:
                avisos.add('Etiqueta: no se encontró «%s»' % nombre)
        return {'category_id': [(4, i) for i in ids]} if ids else {}

    def _asignar_lista_precios(self, partner, registro, avisos):
        """Asigna al contacto la lista de precios del remoto, enlazada por nombre.

        Si no existe una lista local con ese nombre se crea (moneda: la de la lista remota si
        existe aquí, si no la de la compañía). Una lista archivada se reutiliza tal cual.
        """
        extra = registro.get(mapeo.CLAVE_MAPEADO) or {}
        nombre = (extra.get('property_product_pricelist') or '').strip()
        if not nombre or 'property_product_pricelist' not in partner._fields:
            return
        Lista = self.env['product.pricelist'].with_context(active_test=False)
        lista = Lista.search([('name', '=', nombre)], order='id', limit=1)
        if not lista:
            moneda = self.env.company.currency_id
            nombre_moneda = extra.get(mapeo.CLAVE_MONEDA_LISTA)
            if nombre_moneda:
                res = self.env['res.currency'].with_context(active_test=False).search(
                    [('name', '=', nombre_moneda)], limit=1)
                if res:
                    moneda = res
            lista = Lista.create({'name': nombre, 'currency_id': moneda.id})
            avisos.add('Lista de precios «%s» creada' % nombre)
        if lista.active is False:
            avisos.add('Lista de precios «%s» está archivada' % nombre)
        if partner.property_product_pricelist != lista:
            partner.property_product_pricelist = lista

    def _compania_almacen(self, registro):
        """Compañía local del almacén remoto (por nombre); si no se encuentra, la actual."""
        valor = registro.get('company_id')
        if isinstance(valor, (list, tuple)) and len(valor) > 1 and valor[1]:
            res = self.env['res.company'].name_search(valor[1], operator='=', limit=1)
            if res:
                return self.env['res.company'].browse(res[0][0])
        return self.env.company

    def _buscar_almacen(self, modelo, registro):
        """Almacén local con el mismo CÓDIGO en la misma compañía (incluye archivados).

        El código se recorta a 5 caracteres, como lo hace Odoo 19. Solo si el remoto no trae
        código se usa el nombre como último recurso.
        """
        compania = self._compania_almacen(registro)
        codigo = (registro.get('code') or '').strip()[:5]
        dominio = [('company_id', '=', compania.id)]
        if codigo:
            dominio.append(('code', '=', codigo))
        else:
            nombre = (registro.get('name') or '').strip()
            if not nombre:
                return modelo.browse()
            dominio.append(('name', '=', nombre))
        return modelo.with_context(active_test=False).search(dominio, order='id', limit=1)

    def _codigo_almacen_libre(self, modelo, codigo, compania, excluir=None):
        """Devuelve un código de almacén (máx. 5 caracteres) que no esté usado en la compañía."""
        codigo = (codigo or '').strip()[:5] or 'WH'
        usados = set(modelo.with_context(active_test=False).search(
            [('company_id', '=', compania.id)] + ([('id', '!=', excluir.id)] if excluir else []))
            .mapped('code'))
        if codigo not in usados:
            return codigo
        for n in range(1, 1000):
            sufijo = str(n)
            candidato = codigo[:5 - len(sufijo)] + sufijo
            if candidato not in usados:
                return candidato
        raise UserError('No se pudo asignar un código libre al almacén «%s».' % codigo)

    def _clave_remota(self, modelo, id_remoto):
        """Clave «servidor#base#id» del registro remoto (solo modelos de MODELOS_CLAVE_REMOTA)."""
        if modelo._name not in mapeo.MODELOS_CLAVE_REMOTA or mapeo.CAMPO_CLAVE_REMOTA not in modelo._fields:
            return False
        return mapeo.clave_remota(self.conexion_id.url, self.conexion_id.db_name, id_remoto)

    def _buscar_existente(self, modelo, registro, locales=None):
        """Registro local que coincide con el remoto, o vacío.

        Primero por la clave remota (id del registro en el origen), después según
        CLAVES_COINCIDENCIA. Busca también entre archivados. Si hay varios, el de menor id.
        """
        clave = self._clave_remota(modelo, registro.get('id'))
        if clave:
            encontrado = modelo.with_context(active_test=False).search(
                [(mapeo.CAMPO_CLAVE_REMOTA, '=', clave)], order='id', limit=1)
            if encontrado:
                return encontrado
        if modelo._name == 'stock.warehouse':
            return self._buscar_almacen(modelo, registro)
        if modelo._name == 'res.partner':
            return self._buscar_contacto(modelo, registro, locales)
        for campo in CLAVES_COINCIDENCIA.get(modelo._name, ()):
            valor = registro.get(campo)
            if isinstance(valor, str):
                valor = valor.strip()
            if not valor or campo not in modelo._fields:
                continue
            encontrado = modelo.with_context(active_test=False).search(
                [(campo, '=', valor)], order='id', limit=1)
            if encontrado:
                return encontrado
        return modelo.browse()

    def _buscar_contacto(self, modelo, registro, locales=None):
        """Contacto local que corresponde al remoto, sin mezclar empresa y contactos.

        - Sin empresa en el remoto: se busca por identificación fiscal entre los contactos que
          tampoco tienen empresa aquí.
        - Con empresa (contacto hijo): NUNCA por identificación fiscal (los hijos heredan la de
          la empresa y se confundirían con ella). Se busca por nombre (y correo si lo trae)
          entre los contactos que ya tienen empresa, con la misma empresa si se puede saber.
        """
        Contacto = modelo.with_context(active_test=False)
        padre = registro.get('parent_id')
        if not padre:
            vat = (registro.get('vat') or '').strip()
            if not vat or 'vat' not in modelo._fields:
                return modelo.browse()
            return Contacto.search([('vat', '=', vat), ('parent_id', '=', False)],
                                   order='id', limit=1)
        nombre = (registro.get('name') or '').strip()
        if not nombre:
            return self._buscar_hijo_sin_nombre(modelo, registro, locales or {})
        dominio = [('name', '=', nombre), ('parent_id', '!=', False)]
        correo = (registro.get('email') or '').strip()
        if correo:
            dominio.append(('email', '=', correo))
        nombre_padre = padre[1] if isinstance(padre, (list, tuple)) and len(padre) > 1 else None
        if nombre_padre:
            dominio += ['|', ('parent_id.complete_name', '=', nombre_padre),
                        ('parent_id.name', '=', nombre_padre)]
        return Contacto.search(dominio, order='id', limit=1)

    def _padre_para_coincidencia(self, modelo, valor, locales):
        """Empresa local de un contacto hijo remoto, para compararlo (primera pasada): la ya
        cargada en esta carga, luego por clave remota y por último por nombre."""
        if not isinstance(valor, (list, tuple)) or not valor:
            return modelo.browse()
        if locales.get(valor[0]):
            return locales[valor[0]]
        Contacto = modelo.with_context(active_test=False)
        clave = self._clave_remota(modelo, valor[0])
        if clave:
            res = Contacto.search([(mapeo.CAMPO_CLAVE_REMOTA, '=', clave)], order='id', limit=1)
            if res:
                return res
        nombre = ((valor[1] if len(valor) > 1 else '') or '').strip()
        if not nombre:
            return modelo.browse()
        base = ['|', ('complete_name', '=', nombre), ('name', '=', nombre)]
        return (Contacto.search(base + [('parent_id', '=', False)], order='id', limit=1)
                or Contacto.search(base, order='id', limit=1))

    def _buscar_hijo_sin_nombre(self, modelo, registro, locales):
        """Contacto hijo sin nombre propio (p. ej. dirección «Otra»): no se puede buscar por
        nombre; se compara (empresa, tipo, nombre, calle, ciudad, correo, teléfono) con los
        vacíos tratados como iguales entre sí. Si el remoto no trae ningún dato propio, no se
        asocia a ningún contacto (se crea)."""
        propios = [c for c in mapeo.CAMPOS_CLAVE_HIJO if c != 'name'
                   and isinstance(registro.get(c), str) and registro[c].strip()]
        if not propios:
            return modelo.browse()
        padre = self._padre_para_coincidencia(modelo, registro.get('parent_id'), locales)
        dominio = [('parent_id', '=', padre.id or False),
                   ('type', '=', registro.get('type') or 'contact')]
        for campo in mapeo.CAMPOS_CLAVE_HIJO:
            if campo not in modelo._fields:
                continue
            valor = registro.get(campo)
            valor = valor.strip() if isinstance(valor, str) else valor
            dominio.append((campo, '=', valor or False))
        return modelo.with_context(active_test=False).search(dominio, order='id', limit=1)

    @staticmethod
    def _crea_ciclo(hijo, padre):
        """True si asignar `padre` como empresa de `hijo` crea (o ya hay) una jerarquía circular."""
        visto = set()
        actual = padre
        while actual:
            if actual == hijo or actual.id in visto:
                return True
            visto.add(actual.id)
            actual = actual.parent_id
        return False

    def _buscar_padre(self, modelo, valor, locales, hijo):
        """Empresa local del contacto `hijo` (segunda pasada): primero la que se descargó en
        esta misma carga (por id remoto), luego por nombre entre los contactos sin empresa y
        por último entre cualquiera. Nunca devuelve al propio contacto."""
        if not isinstance(valor, (list, tuple)) or not valor:
            return modelo.browse()
        local = locales.get(valor[0])
        if local and local != hijo:
            return local
        nombre = (valor[1] if len(valor) > 1 else '') or ''
        nombre = nombre.strip()
        if not nombre:
            return modelo.browse()
        Contacto = modelo.with_context(active_test=False)
        base = [('id', '!=', hijo.id), '|', ('complete_name', '=', nombre), ('name', '=', nombre)]
        return (Contacto.search(base + [('parent_id', '=', False)], order='id', limit=1)
                or Contacto.search(base, order='id', limit=1))

    def _asignar_padres(self, modelo, pendientes, locales, avisos):
        """Segunda pasada: empresa de cada contacto, ya con todos creados. Si la empresa
        crearía un ciclo (o fuera el propio contacto) no se asigna y se deja un aviso."""
        for hijo, registro in pendientes:
            valor = registro.get('parent_id')
            if not valor:
                continue
            padre = self._buscar_padre(modelo, valor, locales, hijo)
            nombre_padre = valor[1] if len(valor) > 1 else valor[0]
            if not padre:
                avisos.add('Contacto «%s»: no se encontró su empresa «%s»' % (hijo.name, nombre_padre))
            elif self._crea_ciclo(hijo, padre):
                avisos.add('Contacto «%s»: no se asignó la empresa «%s» porque crearía una '
                           'jerarquía circular' % (hijo.name, padre.display_name))
            elif hijo.parent_id != padre:
                hijo.write({'parent_id': padre.id})

    def _ajustar_almacen(self, modelo, registro, vals, existente):
        """Evita errores de stock.warehouse (nombre y código únicos por compañía, archivado).

        - Existente (mismo código y compañía): solo se actualiza (nombre, etc.); el código y
          la compañía no se cambian.
        - Nuevo: se crea en la compañía del remoto (o la actual).
        - Nunca se archiva un almacén local (Odoo no deja si tiene ubicaciones por defecto).
        - Si el nombre ya lo usa otro almacén de la compañía, se le agrega el código.
        """
        if vals.get('active') is False:
            vals.pop('active')
        compania = existente.company_id if existente else self._compania_almacen(registro)
        if existente:
            vals.pop('company_id', None)
            vals.pop('code', None)
        else:
            vals['company_id'] = compania.id
            vals['code'] = self._codigo_almacen_libre(
                modelo, vals.get('code') or registro.get('code') or registro.get('name'), compania)
        nombre = (vals.get('name') or '').strip()
        if nombre:
            dominio = [('name', '=', nombre), ('company_id', '=', compania.id)]
            if existente:
                dominio.append(('id', '!=', existente.id))
            if modelo.with_context(active_test=False).search(dominio, limit=1):
                vals['name'] = '%s (%s)' % (nombre, vals.get('code') or existente.code)

    def _cargar(self):
        """Crea o actualiza los registros locales a partir de «resultado».

        Devuelve (creados, actualizados, avisos). Si el registro remoto coincide con uno
        local (ver CLAVES_COINCIDENCIA) se actualiza ese; los valores vacíos no se escriben.

        Todo o nada: si un registro falla se revierte la carga completa.
        """
        self.ensure_one()
        if not self.resultado:
            raise UserError('No hay un archivo de resultado para cargar. Obtenga la información primero.')
        try:
            registros = json.loads(base64.b64decode(self.resultado).decode('utf-8'))
        except ValueError as exc:  # incluye JSON y UTF-8 inválidos
            raise UserError('El campo Resultado no contiene datos válidos.') from exc
        if not isinstance(registros, list):
            raise UserError('El campo Resultado no contiene datos válidos.')
        if self.model_id.model not in self.env:
            raise UserError('El modelo %s no existe en este sistema.' % self.model_id.model)
        modelo = self.env[self.model_id.model]
        avisos = set()
        creados = actualizados = 0
        es_contacto = modelo._name == 'res.partner'
        locales = {}      # id remoto -> registro local (para la segunda pasada de empresas)
        pendientes = []   # (contacto local, registro remoto)
        if es_contacto:
            # Primero los contactos sin empresa: así los hijos encuentran a su empresa ya cargada.
            registros = sorted(registros, key=lambda r: bool(r.get('parent_id')))
        try:
            with self.env.cr.savepoint():
                for registro in registros:
                    vals = self._preparar_valores(registro, modelo, avisos)
                    existente = self._buscar_existente(modelo, registro, locales)
                    clave = self._clave_remota(modelo, registro.get('id'))
                    if clave and (not existente or not existente[mapeo.CAMPO_CLAVE_REMOTA]):
                        vals[mapeo.CAMPO_CLAVE_REMOTA] = clave
                    if modelo._name == 'stock.warehouse':
                        self._ajustar_almacen(modelo, registro, vals, existente)
                    if existente:
                        if vals:
                            existente.write(vals)
                        actualizados += 1
                        local = existente
                    else:
                        local = modelo.create(vals)
                        creados += 1
                    if es_contacto:
                        self._asignar_lista_precios(local, registro, avisos)
                        if registro.get('id') is not None:
                            locales[registro['id']] = local
                        pendientes.append((local, registro))
                if es_contacto:
                    self._asignar_padres(modelo, pendientes, locales, avisos)
        except Exception as exc:  # noqa: BLE001
            raise UserError('No se pudo cargar la información; no se creó ni se actualizó ningún registro. %s' % exc)
        self.state = 'cargado'
        return creados, actualizados, avisos

    def action_cargar(self):
        self.ensure_one()
        if self.state != 'obtenido':
            raise UserError('Solo se puede cargar cuando el estado es Datos obtenidos.')
        creados, actualizados, avisos = self._cargar()
        mensaje = 'Se crearon %s registros y se actualizaron %s.' % (creados, actualizados)
        if avisos:
            mensaje += ' Campos sin relacionar: %s.' % '; '.join(sorted(avisos))
        _logger.info('Carga INCOMEL %s: %s', self.id, mensaje)
        self.resultado_resumen = ((self.resultado_resumen or '').split(' Carga:')[0]
                                  + ' Carga: ' + mensaje)[:1000]
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Cargar información',
                'message': mensaje,
                'type': 'success',
                'sticky': bool(avisos),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    # ---------------------------------------------------------------------- cron
    def _procesar_recurrente(self):
        """Descarga y carga este registro. Lanza excepción si algo falla."""
        self.ensure_one()
        if not self._descargar():
            # _descargar ya dejó el error en resultado/estado
            return False
        self._cargar()
        return True

    @api.model
    def _cron_descarga_recurrente(self):
        """Acción programada: descarga y carga cada registro marcado como recurrente.

        Cada registro va en su propio savepoint: un fallo no detiene a los demás y
        el error queda en su campo Resultado y su estado.
        """
        registros = self.search([('descarga_recurrente', '=', True)])
        ok = 0
        for rec in registros:
            try:
                with self.env.cr.savepoint():
                    if rec._procesar_recurrente():
                        ok += 1
            except Exception as exc:  # noqa: BLE001
                _logger.info('Descarga recurrente INCOMEL %s fallida: %s',
                             rec.id, type(exc).__name__)
                rec._guardar_error(mensaje_error(exc))
        _logger.info('Descarga recurrente INCOMEL: %s de %s registros procesados.',
                     ok, len(registros))
        return True
