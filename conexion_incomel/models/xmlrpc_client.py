"""Cliente XML-RPC mínimo (sin dependencias de Odoo, fácil de probar).

Nunca registra ni devuelve la API Key en mensajes de error.
"""
import http.client
import xmlrpc.client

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

    def descargar(self, model, domain):
        campos = self.campos_descargables(model)
        return self.execute(model, 'search_read', domain or [], fields=campos)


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
