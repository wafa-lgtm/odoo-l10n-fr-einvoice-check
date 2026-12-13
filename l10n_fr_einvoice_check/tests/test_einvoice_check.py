from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.models import BaseModel
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.l10n_fr_einvoice_check.models.einvoice_check import _siren_or_siret_is_valid

# Example SIREN used by INSEE, with its matching VAT number.
VALID_SIREN = '732829320'
VALID_VAT = 'FR44732829320'


@tagged('post_install', '-at_install')
class TestEinvoiceCheck(AccountTestInvoicingCommon):

    @classmethod
    @AccountTestInvoicingCommon.setup_country('fr')
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data['company']
        cls.Check = cls.env['l10n_fr.einvoice.check']
        cls.tax = cls.company_data['default_tax_sale']
        cls.tax.tax_scope = 'service'
        cls.good_customer = cls.env['res.partner'].create({
            'name': "Client correct",
            'is_company': True,
            'company_registry': VALID_SIREN,
            'vat': VALID_VAT,
            'street': "1 rue de la Paix",
            'zip': "75002",
            'city': "Paris",
            'country_id': cls.env.ref('base.fr').id,
        })

    def _invoice(self, partner, taxes=None, move_type='out_invoice', post=False, **extra):
        move = self.env['account.move'].create({
            'move_type': move_type,
            'partner_id': partner.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': "Prestation",
                'price_unit': 100,
                'tax_ids': [Command.set((self.tax if taxes is None else taxes).ids)],
            })],
            **extra,
        })
        if post:
            move.action_post()
        return move

    def _issues(self, record):
        self.Check.action_run()
        return self.Check.search([('res_model', '=', record._name), ('res_id', '=', record.id)])

    def test_identifier_validation(self):
        for number in (VALID_SIREN, '73282932000074', '35600000000048', '35600000049837'):
            self.assertTrue(_siren_or_siret_is_valid(number), number)
        for number in ('732829321', '73282932000075', '7328', '', '732 829 320'):
            self.assertFalse(_siren_or_siret_is_valid(number), number)

    def test_correct_invoice_has_no_issue(self):
        move = self._invoice(self.good_customer)
        self.assertFalse(self._issues(move))
        self.assertFalse(self._issues(self.good_customer))
        self.assertFalse(self._issues(self.tax))

    def test_customer_identifiers(self):
        cases = [
            ({'company_registry': False, 'vat': False}, "absent"),
            ({'company_registry': '732 829 320', 'vat': False}, "illisible"),
            ({'company_registry': '732829321', 'vat': False}, "clé de contrôle"),
            ({'company_registry': '552100554'}, "deux entreprises"),
        ]
        for values, expected in cases:
            with self.subTest(expected=expected):
                partner = self.good_customer.copy(values)
                self._invoice(partner)
                issue = self._issues(partner)
                self.assertEqual(issue.mapped('severity'), ['1_blocking'])
                self.assertIn(expected, issue.problem)

    def test_siren_only_in_vat(self):
        """ Odoo 17 and 18 do not read the SIREN from the VAT number: the customer becomes a private individual. """
        partner = self.good_customer.copy({'company_registry': False, 'vat': VALID_VAT})
        partner.company_registry = False
        self._invoice(partner)
        issue = self._issues(partner)
        if hasattr(partner, '_l10n_fr_get_siren'):  # Odoo 19 reads it
            self.assertNotIn("SIREN absent", ' '.join(issue.mapped('problem')))
            return
        self.assertIn("que dans le numéro de TVA", issue.problem)
        self.assertIn(VALID_SIREN, issue.solution)

    def test_empty_platform_identifier(self):
        if self.env['ir.module.module']._get('l10n_fr_pdp').state != 'installed':
            self.skipTest("l10n_fr_pdp is not installed")
        self._invoice(self.good_customer)
        self.good_customer.peppol_endpoint = False
        self.assertIn("identifiant de facturation électronique vide", self._issues(self.good_customer).problem)
        # The advised fix must work.
        self.good_customer.company_registry = False
        self.good_customer.company_registry = VALID_SIREN
        self.assertFalse(self._issues(self.good_customer))

    def test_outdated_platform_identifier(self):
        if self.env['ir.module.module']._get('l10n_fr_pdp').state != 'installed':
            self.skipTest("l10n_fr_pdp is not installed")
        self._invoice(self.good_customer)
        self.good_customer.peppol_endpoint = '552100554'  # valid, but another company
        self.assertIn("différent du SIREN", self._issues(self.good_customer).problem)

    def test_ignored_customers(self):
        individual = self.env['res.partner'].create({'name': "Particulier", 'country_id': self.env.ref('base.fr').id})
        foreigner = self.env['res.partner'].create({
            'name': "GmbH", 'is_company': True, 'country_id': self.env.ref('base.de').id,
        })
        for partner in (individual, foreigner):
            self._invoice(partner)
            self.assertFalse(self._issues(partner))

    def test_customer_without_country(self):
        partner = self.good_customer.copy({'country_id': False, 'vat': False, 'company_registry': VALID_SIREN})
        self._invoice(partner)
        self.assertIn("Pays absent.", self._issues(partner).mapped('problem'))

    def test_line_taxes(self):
        no_tax = self._invoice(self.good_customer, taxes=self.env['account.tax'])
        self.assertEqual(self._issues(no_tax).severity, '1_blocking')
        no_tax.action_post()
        self.assertEqual(self._issues(no_tax).severity, '2_warning')

        two_taxes = self._invoice(self.good_customer, taxes=self.tax + self.tax.copy({'name': "Autre"}))
        self.assertIn("plusieurs taxes", self._issues(two_taxes).problem)

        eco = self.env['account.tax'].create({'name': "Eco", 'amount_type': 'fixed', 'amount': 1, 'type_tax_use': 'sale'})
        self.assertFalse(self._issues(self._invoice(self.good_customer, taxes=self.tax + eco)))

    def test_credit_note_origin(self):
        refund = self._invoice(self.good_customer, move_type='out_refund')
        self.assertIn("facture d'origine", self._issues(refund).problem)

    def test_delivery_address(self):
        delivery = self.env['res.partner'].create({
            'name': "Dépôt", 'type': 'delivery', 'parent_id': self.good_customer.id,
            'street': "Zone nord", 'zip': False, 'city': "Lyon", 'country_id': self.env.ref('base.fr').id,
        })
        for _unused in range(2):
            self._invoice(self.good_customer, partner_shipping_id=delivery.id)
        issue = self._issues(delivery)
        self.assertEqual(len(issue), 1, "one line per address, not per invoice")
        self.assertIn("code postal", issue.problem)
        self.assertEqual(issue.severity, '2_warning')
        delivery.country_id = False
        self.assertEqual(self._issues(delivery).severity, '1_blocking')

    def test_product_and_tax_setup(self):
        product = self.env['product.product'].create({'name': "Sans taxe", 'taxes_id': False})
        self.tax.tax_scope = False
        move = self._invoice(self.good_customer)
        move.invoice_line_ids.product_id = product
        move.invoice_line_ids.tax_ids = self.tax
        self.assertTrue(self._issues(product.product_tmpl_id))
        self.assertIn("Portée", self._issues(self.tax).problem)

    def test_company(self):
        self.company.partner_id.write({'company_registry': False, 'vat': False, 'street': False})
        self.Check.action_run()
        problems = ' '.join(self.Check.search([('category', '=', '1_company')]).mapped('problem'))
        for expected in ("SIREN absent", "TVA absent", "rue", "plateforme agréée"):
            self.assertIn(expected, problems)

    def test_scan_changes_no_business_data(self):
        partner = self.good_customer.copy({'company_registry': False, 'vat': False, 'street': False})
        move = self._invoice(partner, taxes=self.env['account.tax'], post=True)
        self.env.flush_all()
        touched = []

        def spy(method_name):
            original = getattr(BaseModel, method_name)

            def wrapper(records, *args, **kwargs):
                touched.append(records._name)
                return original(records, *args, **kwargs)
            return patch.object(BaseModel, method_name, wrapper)

        with spy('create'), spy('write'), spy('unlink'):
            self.Check.action_run()
        self.assertEqual(set(touched), {'l10n_fr.einvoice.check'})
        self.assertEqual(move.state, 'posted')

    def test_rerun_replaces_results(self):
        self._invoice(self.good_customer.copy({'company_registry': False, 'vat': False}))
        action = self.Check.action_run()
        first = self.Check.search_count(action['domain'])
        self.Check.action_run()
        self.assertTrue(first)
        self.assertEqual(self.Check.search_count(action['domain']), first)

    def test_refused_outside_france(self):
        self.company.account_fiscal_country_id = self.env.ref('base.be')
        with self.assertRaises(UserError):
            self.Check.action_run()
