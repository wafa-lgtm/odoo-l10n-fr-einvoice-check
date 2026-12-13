import re

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

# Same territories as Odoo's own l10n_fr_pdp module.
FRENCH_COUNTRY_CODES = ('FR', 'GP', 'MQ', 'RE')
VAT_SIREN_RE = re.compile(r'FR[A-Z0-9]{2}(\d{9})', re.IGNORECASE)
LA_POSTE_SIREN = '356000000'
ADDRESS_FIELDS = {'street': "rue", 'zip': "code postal", 'city': "ville"}


def _luhn_is_valid(number):
    total = 0
    for position, char in enumerate(reversed(number)):
        digit = int(char) * (2 if position % 2 else 1)
        total += digit - 9 if digit > 9 else digit
    return total % 10 == 0


def _siren_or_siret_is_valid(number):
    if not re.fullmatch(r'\d{9}|\d{14}', number, re.ASCII):
        return False
    # La Poste's establishments do not follow Luhn: the sum of their digits is a multiple of 5.
    if len(number) == 14 and number.startswith(LA_POSTE_SIREN) and sum(map(int, number)) % 5 == 0:
        return True
    return _luhn_is_valid(number[:9]) and _luhn_is_valid(number)


class EinvoiceCheck(models.TransientModel):
    _name = 'l10n_fr.einvoice.check'
    _description = "Point à corriger pour la facturation électronique"
    _order = 'severity, category, id'

    company_id = fields.Many2one('res.company', string="Société", readonly=True)
    severity = fields.Selection(
        [('1_blocking', "Bloquant"), ('2_warning', "À vérifier")],
        string="Gravité", readonly=True,
    )
    category = fields.Selection(
        [
            ('1_company', "Ma société"),
            ('2_customer', "Clients"),
            ('3_invoice', "Factures"),
            ('4_product', "Produits"),
            ('5_tax', "Taxes"),
        ],
        string="Catégorie", readonly=True,
    )
    res_model = fields.Char(readonly=True)
    res_id = fields.Integer(readonly=True)
    name = fields.Char(string="Élément", readonly=True)
    problem = fields.Text(string="Problème", readonly=True)
    solution = fields.Text(string="Que faire", readonly=True)

    def action_open(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'views': [(False, 'form')],
        }

    @api.model
    def action_run(self):
        """Scan the current company and show the result. Only writes its own temporary lines."""
        company = self.env.company
        if company.account_fiscal_country_id.code not in FRENCH_COUNTRY_CODES:
            raise UserError("Ce diagnostic concerne uniquement les sociétés dont le pays fiscal est la France.")
        own_lines = [('create_uid', '=', self.env.uid)]
        self.search(own_lines).unlink()

        moves = self._get_moves(company)
        lines = moves.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
        self.create([
            {'company_id': company.id, **vals}
            for vals in (
                *self._check_company(company),
                *self._check_customers(moves.commercial_partner_id),
                *self._check_delivery_addresses(moves),
                *self._check_invoices(moves),
                *self._check_products(lines.product_id.product_tmpl_id, company),
                *self._check_taxes(lines),
            )
        ])
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_fr_einvoice_check.action_einvoice_check_result')
        action['domain'] = own_lines
        return action

    # -------------------------------------------------------------------------
    # HELPERS
    # -------------------------------------------------------------------------

    @api.model
    def _get_moves(self, company):
        """Customer invoices and credit notes of the last 12 months, plus undated drafts."""
        return self.env['account.move'].search([
            ('company_id', '=', company.id),
            ('move_type', 'in', ('out_invoice', 'out_refund')),
            ('state', '!=', 'cancel'),
            '|', ('invoice_date', '=', False),
            ('invoice_date', '>=', fields.Date.context_today(self) - relativedelta(years=1)),
        ])

    @api.model
    def _issue(self, severity, category, record, problem, solution):
        name = record.display_name
        if record._name == 'account.move':
            name = f"{name} - {record.partner_id.display_name}"  # drafts have no number
        return {
            'severity': severity,
            'category': category,
            'res_model': record._name,
            'res_id': record.id,
            'name': name,
            'problem': problem,
            'solution': solution,
        }

    @api.model
    def _check_siren(self, partner, category):
        number = self._get_siren_number(partner)
        vat_match = VAT_SIREN_RE.fullmatch((partner.vat or '').replace(' ', ''))
        vat_siren = vat_match and vat_match.group(1)
        if not re.fullmatch(r'\d{9}|\d{14}', number, re.ASCII):
            if number:
                problem = f"SIREN/SIRET illisible : « {number} »."
            elif vat_siren:
                problem = "SIREN absent : il n'apparaît que dans le numéro de TVA."
            else:
                problem = "SIREN absent."
            if category == '2_customer':
                problem += " Odoo peut traiter ce client comme un particulier, sans message d'erreur."
            # Odoo 17 and 18 do not read the SIREN from the VAT number, but it helps to find it.
            hint = f" D'après la TVA : {vat_siren}." if vat_siren else ""
            yield self._issue('1_blocking', category, partner, problem,
                              f"Saisir le SIREN (9 chiffres, sans espace) dans « {self._siren_field_label()} », onglet Ventes & Achats.{hint}"
                              if category == '2_customer' else f"Saisir le SIREN (9 chiffres, sans espace) sur la fiche de la société.{hint}")
            return
        if not _siren_or_siret_is_valid(number):
            yield self._issue('1_blocking', category, partner,
                              f"SIREN/SIRET faux : la clé de contrôle de {number} ne correspond pas.",
                              "Vérifier le numéro sur annuaire-entreprises.data.gouv.fr.")
        if vat_siren and number[:9] != vat_siren:
            yield self._issue('1_blocking', category, partner,
                              f"Le SIREN ({number[:9]}) et le numéro de TVA ({partner.vat}) désignent deux entreprises différentes.",
                              "Vérifier les deux numéros sur annuaire-entreprises.data.gouv.fr.")

    @api.model
    def _siren_field_label(self):
        if hasattr(self.env['res.partner'], '_l10n_fr_get_siren'):  # Odoo 19
            return "Siren/Siret"
        return self.env['res.partner'].fields_get(['company_registry'], ['string'])['company_registry']['string']

    @api.model
    def _get_siren_number(self, partner):
        # `siret` exists up to Odoo 18 and has priority there; Odoo 19 only keeps `company_registry`.
        number = ('siret' in partner._fields and partner.siret) or partner.company_registry or ''
        if not re.fullmatch(r'\d{9}|\d{14}', number, re.ASCII) and hasattr(partner, '_l10n_fr_get_siren'):
            return partner._l10n_fr_get_siren() or number  # Odoo 19 also reads the SIREN from the VAT number
        return number

    @api.model
    def _missing_address_parts(self, partner):
        return ", ".join(label for field, label in ADDRESS_FIELDS.items() if not partner[field])

    # -------------------------------------------------------------------------
    # CHECKS
    # -------------------------------------------------------------------------

    @api.model
    def _check_company(self, company):
        partner = company.partner_id
        yield from self._check_siren(partner, '1_company')
        if not company.vat:
            yield self._issue('2_warning', '1_company', company, "Numéro de TVA absent.",
                              "Le saisir, sauf si l'entreprise n'en a pas (franchise en base).")
        missing = self._missing_address_parts(partner)
        if not partner.country_id:
            missing = ", ".join(filter(None, (missing, "pays")))
        if missing:
            yield self._issue('1_blocking', '1_company', company, f"Adresse incomplète : {missing}.",
                              "Compléter l'adresse de la société.")

        platform_active = (
            'account_peppol_proxy_state' in company._fields
            and company.account_peppol_proxy_state == 'receiver'
            and 'pdp' in company.account_edi_proxy_client_ids.mapped('proxy_type')
        )
        if not platform_active:
            installed = self.env['ir.module.module'].sudo()._get('l10n_fr_pdp').state == 'installed'
            yield self._issue(
                '2_warning', '1_company', company,
                "La plateforme agréée n'est pas activée dans Odoo. La réception est obligatoire depuis le 1er septembre 2026.",
                "Si aucune autre plateforme n'est déjà choisie, l'activer dans les paramètres de facturation."
                if installed else
                "Si aucune autre plateforme n'est déjà choisie, mettre Odoo à jour puis installer le module l10n_fr_pdp.",
            )

    @api.model
    def _check_customers(self, partners):
        platform_installed = self.env['ir.module.module'].sudo()._get('l10n_fr_pdp').state == 'installed'
        siret_hint = "Le champ SIRET seul ne suffit pas. " if 'siret' in partners._fields else ""
        for partner in partners:
            if not partner.is_company and not partner.vat:
                continue  # private individual
            if not partner.country_id:
                yield self._issue('1_blocking', '2_customer', partner, "Pays absent.",
                                  "Choisir le pays : sans lui, Odoo refuse de créer la facture électronique.")
            elif partner.country_id.code not in FRENCH_COUNTRY_CODES:
                continue  # foreign customer: e-reporting, not e-invoicing
            siren_issues = list(self._check_siren(partner, '2_customer'))
            yield from siren_issues
            # The identifier used for sending (scheme 0225) is stored. It stays empty for customers created before
            # l10n_fr_pdp was installed, and keeps its old value when only the SIRET field is corrected.
            identifier = platform_installed and partner.peppol_eas == '0225' and partner.peppol_endpoint or ''
            if (
                platform_installed and partner.country_id and not siren_issues
                and not identifier.startswith(self._get_siren_number(partner)[:9])
            ):
                yield self._issue('1_blocking', '2_customer', partner,
                                  "SIREN correct, mais identifiant de facturation électronique vide ou différent du SIREN.",
                                  f"Effacer puis ressaisir le SIREN dans « {self._siren_field_label()} », onglet Ventes & Achats. "
                                  f"{siret_hint}En masse : exporter puis réimporter cette colonne.")
            if missing := self._missing_address_parts(partner):
                yield self._issue('2_warning', '2_customer', partner, f"Adresse incomplète : {missing}.",
                                  "Compléter l'adresse du client.")

    @api.model
    def _check_invoices(self, moves):
        for move in moves:
            if move.state == 'draft':
                severity, advice = '1_blocking', "Corriger ce brouillon avant de le valider."
            else:
                severity, advice = '2_warning', "Ne pas modifier cette facture validée : corriger la cause pour les prochaines."
            lines = move.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
            # Fixed taxes are eco-contributions: Odoo accepts them next to the single VAT tax.
            bad_tax_count = sum(
                len(line.tax_ids.flatten_taxes_hierarchy().filtered(lambda tax: tax.amount_type != 'fixed')) != 1
                for line in lines
            )
            if bad_tax_count:
                yield self._issue(severity, '3_invoice', move,
                                  f"{bad_tax_count} ligne(s) sans taxe ou avec plusieurs taxes. Odoo en exige exactement une, même à 0 %.",
                                  advice)
            if unnamed_count := sum(not line.name and not line.product_id for line in lines):
                yield self._issue(severity, '3_invoice', move, f"{unnamed_count} ligne(s) sans produit ni libellé.", advice)
            if move.move_type == 'out_refund' and not move.reversed_entry_id:
                yield self._issue(severity, '3_invoice', move, "Avoir sans facture d'origine.",
                                  "Créer les avoirs avec le bouton « Avoir » de la facture concernée.")

    @api.model
    def _check_delivery_addresses(self, moves):
        moves = moves.filtered(lambda move: move.partner_shipping_id != move.commercial_partner_id)
        for delivery in moves.partner_shipping_id:
            missing = self._missing_address_parts(delivery)
            if not delivery.country_id:
                missing = ", ".join(filter(None, (missing, "pays")))
            if missing:
                drafts = moves.filtered(lambda move: move.partner_shipping_id == delivery and move.state == 'draft')
                # Odoo only refuses the invoice when the country is missing.
                severity = '1_blocking' if drafts and not delivery.country_id else '2_warning'
                yield self._issue(severity, '2_customer', delivery, f"Adresse de livraison incomplète : {missing}.",
                                  "Compléter cette adresse : elle doit figurer sur la facture.")

    @api.model
    def _check_products(self, products, company):
        for product in products:
            # Taxes may belong to a parent company when the company is a branch.
            if not product.taxes_id.filtered(lambda tax: tax.company_id in company.parent_ids):
                yield self._issue('2_warning', '4_product', product, "Aucune taxe de vente par défaut.",
                                  "Ajouter une taxe de vente, même à 0 %, pour éviter les lignes sans taxe.")

    @api.model
    def _check_taxes(self, lines):
        for tax in lines.tax_ids.flatten_taxes_hierarchy():
            if tax.amount_type != 'fixed' and not tax.tax_scope:
                yield self._issue('2_warning', '5_tax', tax,
                                  "Portée de la taxe vide : Odoo déclarera ces ventes comme des biens.",
                                  "Choisir « Biens » ou « Services » dans le champ « Portée de la taxe ».")
