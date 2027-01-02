/** @odoo-module **/

import { registry } from "@web/core/registry";
import { X2ManyField, x2ManyField } from "@web/views/fields/x2many/x2many_field";
import { ListRenderer } from "@web/views/list/list_renderer";

// Solo se usa en la tabla de disponibilidad de CRM. El clic en una celda
// ejecuta el mismo botón de selección de Odoo, con su guardado y validaciones.
export class IncomelDisponibilidadListRenderer extends ListRenderer {
    async onCellClicked(record, column, ev) {
        if (ev.target.special_click || record.data.seleccionado) {
            return;
        }
        const row = ev.target.closest("tr.o_data_row");
        const button = row?.querySelector("button.o_incomel_seleccionar_fila");
        if (button && !button.disabled) {
            button.click();
        }
    }
}

export class IncomelDisponibilidadSeleccionField extends X2ManyField {
    static components = {
        ...X2ManyField.components,
        ListRenderer: IncomelDisponibilidadListRenderer,
    };

    // Impide cualquier apertura alternativa del formulario del resultado.
    async openRecord() {}
}

registry.category("fields").add("incomel_disponibilidad_seleccion", {
    ...x2ManyField,
    component: IncomelDisponibilidadSeleccionField,
});
