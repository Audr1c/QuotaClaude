# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Des personnes qui utilisent Claude (surtout Claude Code) avec un forfait à quota, sur leur propre machine. Elles jettent un œil au widget plusieurs fois par jour, pendant qu'elles travaillent.

La question qu'elles se posent en premier : **« Puis-je continuer ? »** (est-ce que je tiens jusqu'au reset à ce rythme, et sinon quand est-ce que ça bloque). Où part le quota et combien il vaut viennent ensuite.

## Product Purpose

Enregistrer le quota de 5 heures et celui de la semaine, le comparer au temps écoulé, et montrer s'il reste de la marge. Le tracker marche seul. Le mod compagnon Plugin Claude Usage montre l'essentiel dans Claude Code.

## Positioning

Le quota est comparé au **rythme** (la part de la fenêtre déjà écoulée), et les deux fenêtres sont reliées par un ratio mesuré : ce que coûte une fenêtre de 5 h pleine en % de la semaine.

## Operating Context

Page servie en local (`127.0.0.1:8765`), PWA, vue VS Code, mod Claude Code. Sept niveaux de détail, de deux barres fines à tout. Anglais et français.

## Capabilities and Constraints

- L'API de quota n'est pas documentée et peut changer sans préavis.
- Aucune dépendance côté page : HTML, CSS et JavaScript simples, sous une CSP stricte.
- Certains forfaits n'ont pas de limite de 5 h : l'interface doit marcher avec la semaine seule.
- Vocabulaire : `%⁵` est une part de la fenêtre de 5 h, `%⁷` une part de la semaine.

## Brand Commitments

- **L'anneau** (jauge à 270°, graduations de temps dehors, % dedans, repères de rythme) est la signature du produit. On peut l'enrichir, pas le remplacer.
- Bleu = fenêtre de 5 h, clay = semaine, violet = contexte (dans le mod).

## Product Principles

1. Répondre d'abord à « Puis-je continuer ? », détailler ensuite.
2. Dire la même chose avec les mêmes mots et les mêmes seuils dans le widget et dans le mod.
3. Ne jamais afficher un chiffre qui n'a pas de sens : le dire en mots.
4. Montrer l'incertitude (intervalle, âge du relevé) quand elle change la décision.
