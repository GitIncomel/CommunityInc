/** @odoo-module **/

import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Many2OneField, buildM2OFieldDescription } from "@web/views/fields/many2one/many2one_field";

// Widget local de la lista de precios del CRM: no altera otros campos many2one.
export class IncomelPricelistConfirmField extends Many2OneField {
    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
    }

    get m2oProps() {
        return {
            ...super.m2oProps,
            update: (value, options = {}) => this.confirmPricelist(value, options),
        };
    }

    async confirmPricelist(value, options) {
        const { record, name } = this.props;
        const partnerId = record.data.partner_id?.id || false;
        const companyId = record.data.company_id?.id || false;
        const setList = (lista, confirmacion = false) => record.update({
            [name]: lista,
            incomel_confirmacion_lista: confirmacion,
        }, options);
        if (!value?.id || !partnerId) {
            return setList(value);
        }
        const datos = await this.orm.call("crm.lead", "incomel_comparar_listas_contacto", [
            partnerId, companyId, value.id,
        ]);
        const sameContact = () => (record.data.partner_id?.id || false) === partnerId &&
            (record.data.company_id?.id || false) === companyId;
        if (!sameContact()) {
            return;
        }
        if (!datos.diferentes) {
            return setList(datos.seleccionada);
        }
        // Sin tarifa específica válida no existe una alternativa que elegir.
        if (!datos.actual_permitida) {
            return setList(datos.seleccionada, datos.confirmacion);
        }
        const actual = datos.actual.display_name;
        const seleccionada = datos.seleccionada.display_name;
        const body = `El contacto ${datos.contacto} tiene una lista diferente.\n\n` +
            `Lista del contacto: ${actual}\n` +
            `Lista seleccionada: ${seleccionada}\n\n` +
            "¿Cuál lista de precios desea utilizar? Si elige la lista seleccionada, se actualizará también el contacto al guardar la oportunidad.";
        return new Promise((resolve) => {
            this.dialog.add(ConfirmationDialog, {
                title: "Seleccionar lista de precios",
                body,
                confirmLabel: `Usar ${seleccionada}`,
                confirm: async () => {
                    if (sameContact()) {
                        await setList(datos.seleccionada, datos.confirmacion);
                    }
                },
                cancelLabel: datos.actual_permitida ? `Usar ${actual}` : "Cancelar",
                cancel: async () => {
                    if (datos.actual_permitida && sameContact()) {
                        await setList(datos.actual);
                    }
                },
                // La X y Escape no eligen ninguna de las listas.
                dismiss: () => {},
            }, { onClose: resolve });
        });
    }
}

registry.category("fields").add("incomel_pricelist_confirm", {
    ...buildM2OFieldDescription(IncomelPricelistConfirmField),
});
