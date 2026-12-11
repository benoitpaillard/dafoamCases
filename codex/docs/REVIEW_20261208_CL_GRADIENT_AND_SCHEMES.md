# Revue du brief CL, gradients et schémas — 8 décembre 2026

Document examiné : `BRIEF_20261208_CL_GRADIENT_AND_SCHEMES.md`, révision locale
`ca3c1e1`, SHA-256 `6f182546160f517514238811c4e241911742b9bfd0a4ed70f84c655cdc0866eb`.
Revue documentaire et contrôle des scripts et données locales ; aucun calcul
CFD, lancement distant, changement de configuration ou correction du brief.

Le brief restitue les expériences, mais ses conclusions ne justifient pas encore
une validation des gradients ni le remplacement recommandé de la marge.
Les observations ci-dessous sont classées par conséquence sur cette décision.

## 1. P1 — Les labels de validation ne suivent pas le contrat annoncé

**Brief : lignes 59, 73, 92, 215–222.**

`studies/adaptive_topology/derivatives_design.json`, lignes 9–35, impose une
incertitude combinant bruit et troncature, un test de Taylor et des règles pour
les signaux faibles. `pilot_compare.py` et `pilot_compare_single.py` utilisent
seulement le bruit de répétition, sans test de Taylor. Ils remplacent également
la définition du bruit du contrat par une différence base/répétition divisée
par sqrt(2). Le second script peut même conserver un label `verified` assorti
de `weak signal`.

Exemple recalculé dans le fichier local
`studies/cfd_validity/results/pilot_c/pilot_c2_tol1e10_a10.json` : pour
`flapSeparation` par rapport à `mainShape[10]`, le script annonce `verified`
aux deux pas. À 3 mm, D = 0,03038213, D(h/2) = 0,02937122 et g = 0,02919547.
Avec e_trunc = (4/3)|D(h)−D(h/2)|, le critère supérieur
e_rel + 2u_D/|D| vaut **12,78 %**, et ne satisfait donc pas le plafond de 5 %.
Ce calcul conserve même le bruit plus petit du pilote. Le pas de 1,5 mm ne
peut pas vérifier à lui seul sans paire suivante et test de Taylor.

**Correction proposée :** distinguer accord diagnostique et vérification selon
le contrat ; recalculer les classifications avec le contrat complet avant de
présenter les séparations comme des contraintes dont les gradients sont validés.
Les directions non testées doivent rester explicitement non vérifiées.

## 2. P1 — L'accord de CD ne prouve pas les partielles de CL

**Brief : lignes 103–108 et 217–218.**

L'affirmation que CD utilise le même mode `normalToFlow` est factuellement
incorrecte : `runScript.py`, lignes 485–499, configure CL en `normalToFlow`
et CD en `parallelToFlow`. Un accord de quelques dérivées totales de CD et
de séparation ne teste pas séparément toutes les partielles de CL ni tout le
jacobien résiduel. D1–D3 apportent des contrôles utiles de contexte et de
tolérance GMRES, mais ne constituent pas une preuve générale de la chaîne.

**Correction proposée :** remplacer « machinery is correct » et « force
partials are correct » par la portée exacte des tests réussis. Garder la pente
de « branche lisse locale » comme hypothèse tant qu'un contrôle local des
produits/partielles ou une convergence des différences finies ne la confirme pas.

## 3. P1 — R5 n'isole pas causalement le limiteur

**Brief : lignes 122–125 et 219–220.**

Le passage à `upwind` change simultanément la correction de convection et
l'écoulement calculé : le brief rapporte CL = 3,026 et une pente en incidence
négative, contre environ 3,147 et une pente positive pour la référence.
Conserver le type de condition `inletOutlet` ne prouve pas que ses bascules
restent identiques dans ces écoulements différents. R1 teste la tolérance de
résolution de la loi de paroi, pas toutes les propriétés de cette loi.
Enfin, des sécantes non monotones et un résidu à un ajustement cubique ne
démontrent pas à eux seuls une discontinuité ou une absence de dérivée.

**Correction proposée :** établir la dépendance observée au schéma et la
sensibilité au pas ; qualifier le limiteur de cause suspectée. Ne pas clôturer
le diagnostic de cohérence primal/adjoint sur la seule base de R5.

## 4. P2 — La comparaison NLR7301 ne classe pas les signes de gradients codex

**Brief : lignes 195–202 et 226–227.**

Les résultats soutiennent une meilleure concordance de `linearUpwindV` à
13,1° dans le montage NLR7301 +1 testé. Ils ne mesurent aucune variation de
`mainShape[10]` sur codex. Le brief mentionne lui-même des géométries et nombres
de Reynolds distincts, SA standard contre SA Fv3, ainsi qu'une absence de
convergence en maillage. La réserve « not a direct validation » ne suffit pas
à justifier le classement « most credible sign » qui la précède.

**Correction proposée :** séparer la préférence provisoire de schéma pour la
comparaison NLR7301 de la question encore ouverte du signe sur codex. Présenter
le décalage d'angle de décrochage comme une estimation issue d'un échantillonnage
grossier, et conserver les statuts de convergence des cas séparés/oscillants.

## 5. P2 — Les plafonds de séparation proposés ne sont pas calibrés pour les deux éléments

**Brief : ligne 237.**

La polaire de `CONCLUSIONS.md`, lignes 309–357, donne une séparation du
**principal** de 0,058 à 11°, avec une marge encore positive de 0,004, puis
0,112 à 12°, avec une marge négative de −0,022. Elle ne démontre ni une
équivalence « 0,05–0,06 correspond à marge nulle » pour les deux éléments,
ni son maintien lorsque la géométrie change. Le brief ne fournit pas de
calibration correspondante pour le volet. L'accord local de gradients ne
démontre pas non plus qu'un indicateur remplace physiquement la marge.

**Correction proposée :** présenter des plafonds distincts comme hypothèses
de pilote, avec leur provenance, leurs limites et des critères d'évaluation
a posteriori. Distinguer l'approbation de ce changement de contrainte d'une
dérogation éventuelle au seuil de validation de l'objectif : les 5–15 %
annoncés pour CL excèdent le plafond cité de 5 % et ne couvrent pas tous les DVs.

## 6. P2 — Le statut de l'extraction Cp +2 est contradictoire

**Brief : ligne 211 contre lignes 268–270.**

La première indique que les cas +2 utilisent l'extraction corrigée ; la seconde
dit que leur copie distante conserve l'ancienne ligne et exige de relancer
`post_cp.sh`. Le script local contient bien `-fields '(p)'`, mais cela ne
certifie pas la copie distante en cours d'exécution.

**Correction proposée :** retenir un statut horodaté unique, distinguer code
local et script effectivement lancé, puis vérifier les fichiers Cp avant leur
utilisation. La présente revue n'a pas inspecté le serveur.

## Vérifications et limites

- Lecture des passages pertinents de `HANDOFF.md`,
  `FINDINGS_AND_DECISIONS.md`, `MIGRATION.md`, de `CONCLUSIONS.md`, du contrat
  dérivées, des scripts de comparaison et des lanceurs NLR7301.
- `python3 post/restore_handoff.py` : **2 334 fichiers vérifiés**, 46 213 294
  octets. Cela vérifie l'archive, pas les résultats CFD de décembre.
- Rejeu local de `pilot_compare_single.py` sur C2 à 10° et recalcul indépendant
  du terme de troncature. SHA-256 du JSON :
  `1738d04984eb669e0d1dadf51c930c607cdda49bc83096c48efe58c55f0ae434`.
- Pas de nouvelle vérification physique externe, de récupération des journaux
  distants, de contrôle de l'état actuel des jobs ou de relance CFD. Les valeurs
  R/S/NLR restent celles des documents examinés.

La suite utile est une correction des niveaux de preuve et des classifications
dans le brief et sa source `CONCLUSIONS.md`. Aucun choix d'option A/B/C ni
lancement d'optimisation n'est effectué par cette revue.
