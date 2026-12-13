{
    'name': "Diagnostic facturation électronique France",
    'summary': "Liste ce qui bloquera vos factures électroniques : SIREN, adresses, taxes, avoirs. Lecture seule.",
    'version': '1.0.0',
    'category': 'Accounting/Localizations',
    'author': "wafa-lgtm",
    'license': 'LGPL-3',
    'depends': ['account'],
    'data': [
        'security/ir.model.access.csv',
        'views/einvoice_check_views.xml',
    ],
    'images': ['static/description/banner.png'],
}
