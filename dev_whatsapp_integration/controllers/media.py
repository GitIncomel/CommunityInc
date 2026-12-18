import base64
import hashlib
import logging

from odoo import http
from odoo.http import request, Response

_logger = logging.getLogger(__name__)


class WaMediaController(http.Controller):

    @http.route('/whatsapp/media/<int:attachment_id>/<string:token>',
                type='http', auth='none', methods=['GET'], csrf=False)
    def serve_media(self, attachment_id, token, **kw):
        """Serve Odoo attachment with token validation."""
        attachment = request.env['ir.attachment'].sudo().browse(attachment_id)
        if not attachment.exists():
            return Response('Not found', status=404)

        # Validate token
        expected_token = hashlib.sha256(
            f'{attachment.id}-{attachment.checksum}-whatsapp'.encode()
        ).hexdigest()[:32]

        if token != expected_token:
            return Response('Forbidden', status=403)

        # Serve file
        file_data = base64.b64decode(attachment.datas)
        headers = [
            ('Content-Type', attachment.mimetype or 'application/octet-stream'),
            ('Content-Disposition', f'inline; filename="{attachment.name}"'),
            ('Content-Length', len(file_data)),
        ]
        return Response(file_data, headers=headers, status=200)
