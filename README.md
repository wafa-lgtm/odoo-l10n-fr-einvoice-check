# Diagnostic facturation électronique France

Module Odoo gratuit (LGPL-3) pour Odoo 18 et 19. Il parcourt votre base et liste ce qui bloquera vos factures électroniques. **Lecture seule** : il ne modifie aucune de vos données.

*English version below.*

## Utilisation

1. Installez le module.
2. Avec un compte « Facturation : Administrateur », ouvrez **Facturation (ou Comptabilité) > Analyse > Diagnostic facturation électronique**.
3. Cliquez sur **Ouvrir** pour aller à la fiche à corriger, puis relancez le diagnostic.

Le module examine la société active et ses factures clients des 12 derniers mois.

## Contrôles

| Élément | Contrôle |
|---|---|
| Société | SIREN/SIRET, numéro de TVA, adresse, plateforme agréée activée dans Odoo |
| Clients professionnels français facturés | SIREN/SIRET présent et valide, cohérence avec la TVA, pays, adresse, adresse de livraison, identifiant de facturation électronique |
| Factures et avoirs | lignes sans taxe ou avec plusieurs taxes, lignes sans libellé, avoir sans facture d'origine |
| Produits vendus | aucune taxe de vente par défaut |
| Taxes utilisées | « Portée de la taxe » vide (biens ou services) |

## Limites

- Un résultat vide ne prouve pas la conformité. Ce n'est pas un conseil fiscal ou juridique.
- Certains contrôles viennent de la loi, d'autres des règles techniques d'Odoo, par exemple « une seule taxe par ligne ».
- Un client enregistré comme « Individu » sans numéro de TVA est considéré comme un particulier et n'est pas signalé.
- Le module n'envoie rien, ne corrige rien et ne consulte aucun service externe. L'envoi et la réception passent par le module d'Odoo `l10n_fr_pdp`.
- Odoo Online n'accepte pas les modules externes.

Règles officielles : [impots.gouv.fr](https://www.impots.gouv.fr/professionnel/je-passe-la-facturation-electronique) et [Service Public Entreprendre](https://entreprendre.service-public.gouv.fr/vosdroits/F31808).

## English

Free Odoo module (LGPL-3) for Odoo 18 and 19. It scans your database and lists what will block French e-invoicing. **Read-only**: it never changes your data. The interface is in French.

1. Install the module.
2. As an Invoicing administrator, open **Invoicing (or Accounting) > Reporting > Diagnostic facturation électronique**.
3. Click **Ouvrir** to open a record, fix it, then run the check again.

It covers the active company and its customer invoices of the last 12 months: company details, SIREN/SIRET of French business customers, e-invoicing identifiers, customer and delivery addresses, taxes per line, credit notes without an origin, products without a sales tax, and taxes without a scope.

An empty result does not prove compliance, and this is not tax or legal advice. The module sends nothing and calls no external service. Sending and receiving is done by Odoo's own `l10n_fr_pdp` module. Odoo Online does not accept external modules.

## Tests

```
odoo -d test_db -i l10n_fr,l10n_fr_einvoice_check --test-tags /l10n_fr_einvoice_check --stop-after-init
```

Not affiliated with Odoo S.A.
