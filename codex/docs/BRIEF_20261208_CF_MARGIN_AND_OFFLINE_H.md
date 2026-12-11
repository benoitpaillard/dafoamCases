# Brief — marge de Cf différentiable et facteur de forme H hors ligne

**Date :** 8 décembre 2026. **Statut après lancement :** C01 et H01 terminés,
code optionnel et image distincte produits, comparaison sur champs figés
exécutée ; C03 (pilote de gradients) lancé, résultats à venir. Résultats et preuves :
[rapport](../studies/cfd_validity/CF_MARGIN_AND_H_20261208.md) et section
« État après la première session » en fin de brief. Le texte ci-dessous reste
le plan d'origine.

## Objectif et décision de périmètre

Déterminer si un seuil positif de frottement pariétal fournit une alerte utile
avant la séparation et des gradients exploitables pour optimiser des profils
high lift proches du décrochage. Livrer un capteur candidat reproductible,
une vérification bornée de ses dérivées et une comparaison physique avec H.
Un résultat négatif documenté constitue une sortie valide.

L'utilisateur propose explicitement de lever la règle « pas de rebuild » :
ajouter des options à la fonction C++ existante, conserver ses défauts et
son capteur comme témoin, reconstruire les bibliothèques primal et AD sur
jony3, puis réaliser un pilote. Ce brief remplace cette seule restriction
du [brief d'exécution](BRIEF_20261208_STALL_CONSTRAINT_EXECUTION.md).
Il ne remplace ni les exigences de convergence et de calibration, ni le
contrat de gradient, ni les limites de ressources.

Le travail peut commencer avant la fin du NLR +2 à 14,1°. Ce résultat
complétera la calibration ; il n'est pas nécessaire pour écrire le code,
analyser les champs existants ou tester une dérivée sur un état qualifié.
Aucune optimisation de forme ni campagne exhaustive n'entre dans ce lot.
Le gradient de CL reste non qualifié indépendamment du nouveau capteur.

## Évidence, hypothèse et dépendances

| Élément | Statut et conséquence |
|---|---|
| Capteur actuel NLR +1 / linearUpwindV | S_main = 0,00255 / 0,00316 / 0,00279 / 0,00641 à 6 / 10 / 12 / 13,1°. À 14,1°, 0,467 sur un état non convergé. Ce dernier est un instantané, pas une valeur stationnaire validée. |
| Contribution du bord d'attaque | L'audit localise presque tout l'écart de projection à 10° dans les premiers 5 % de l'étendue x. Cela motive une étude des projections, sans établir un masque optimal. |
| Série Cf proposée : 0,003 → 0,05 → 0,14 → 0,20 | Résultat rapporté par l'utilisateur ; script, incidences, champs, seuil, lissage et masque restent à identifier/reproduire. Ne pas le présenter comme vérifié. |
| NLR +2 à 6 / 10 / 13,1° | Disponible. À 13,1°, S_main ≈ 0,00194 au lieu de 0,00641 en +1 : calibration sensible au maillage. |
| NLR +2 / 14,1° | Reprise confirmée depuis 1790, un MPI-8, cap absolu 30000 ; statut vivant à relire avant utilisation. Pas de relance de la file LUST. |
| Captures codex incompressibles | 10° : résidu 9,99e-11, équivalence scalaire/champ à 1,19e-13. 10,5° : exécution achevée selon le handoff ; récupérer et examiner convergence/comparaison avant qualification. |
| Champs pour H | Inventaire à faire : les exports surfaciques seuls sont insuffisants. Aucun nouveau calcul de capture n'est implicitement requis. |

Source des valeurs vérifiées : [audit pariétal](../studies/cfd_validity/STALL_FIELD_AUDIT_20261208.md).
Lire aussi [HANDOFF](../HANDOFF.md), [décisions](FINDINGS_AND_DECISIONS.md),
[migration](MIGRATION.md) et [reclassification](../studies/cfd_validity/STALL_RECLASSIFICATION_20261208.md).
Vérifier le manifeste historique avec `python3 post/restore_handoff.py`.

## Définition du capteur candidat

Pour chaque élément, principal et volet séparément :

\[
C_{f,t,f}=\frac{\boldsymbol{\tau}_{body,f}\cdot\mathbf t_f}{q_\infty},
\qquad
S_{Cf}=\frac{\sum_f A_f w_f\,
\sigma((C_{f,*}-C_{f,t,f})/\varepsilon_{Cf})}{\sum_f A_f w_f},
\qquad \sigma(z)=\frac{1}{1+e^{-z}}.
\]

- `CfThreshold` = C_f,* > 0 : seuil local d'alerte.
- `CfWidth` = epsilon_Cf > 0 : largeur du lissage ; calcul stable de la sigmoid.
- `Smax_main`, `Smax_flap` : plafonds de contrainte distincts, à calibrer.
  Les valeurs 0,05 / 0,14 / 0,20 ne deviennent pas des plafonds par défaut.
- `w` : masque d'extrados lisse existant, multiplié, si activé, par un masque
  chordwise lisse ; le même poids entre au numérateur et au dénominateur.
- `t` : direction de projection choisie, écoulement libre ou tangente géométrique.
  Avec le seuil positif, S_Cf mesure une fraction lissée de faible frottement,
  et ne doit pas être nommée « fraction décollée » ni « marge en degrés ».

Avec une traction dynamique, q_inf = rho_inf U_inf²/2. Avec la traction
cinématique de DASimpleFoam, diviser par U_inf²/2. Employer la densité exacte
enregistrée, jamais la valeur arrondie 1,22523 si une valeur plus précise existe.
Le `wallShearStress` natif porte le signe opposé à la traction utilisée ici.
Conserver et tester explicitement cette conversion.

Le premier pilote garde U_inf et les propriétés du fluide fixes. Une future
variation de vitesse impose de différencier aussi la normalisation, pas de
la recalculer silencieusement hors de la chaîne AD.

### Options et compatibilité

Proposition d'interface à figer avant le build :

| Option | Comportement |
|---|---|
| `measureMode=cfMargin` | Nouveau mode explicite ; les modes `separatedAreaFraction` et `reverseIntensity` conservent leurs calculs historiques. |
| `CfThreshold`, `CfWidth`, normalisation | Obligatoires dans le nouveau mode, unités validées ; valeurs non finies ou largeur nulle refusées. |
| `directionMode=geometricTangent` | Option nouvelle ; `parallelToFlow` reste le défaut. Conserver un axe de référence pour le masque d'extrados. |
| `chordwiseMask=none/smoothWindow` | `none` par défaut. Fenêtre et largeur de transition explicites en coordonnée locale sans dimension. |

Créer des réponses nommées `mainCfMargin` et `flapCfMargin` distinctes des
témoins `mainSeparation` et `flapSeparation`. Aucun renommage des historiques.
Options absentes : même comportement que l'image actuelle, y compris les
deux modes historiques et les projections déjà disponibles.

La tangente doit être orientée vers l'aval sur l'extrados, sans décision
de signe fondée sur le cisaillement instantané. Le mode tangentiel initial
est limité aux surfaces 2D extrudées supportées ; refuser les configurations
non définies plutôt que leur appliquer une tangente arbitraire. Traiter
explicitement l'orientation sur le contour fermé et les faces de fermeture :
la fuite non nulle du masque lisse sur l'intrados interdit d'ignorer ce cas.

Les normales, aires, tangentes, coordonnées du masque et normalisation
surfacique doivent rester dans la chaîne différentiée. Ne pas figer une
normale déformée dans le constructeur, convertir un scalaire AD en `double`,
ou sélectionner brutalement les faces. Éviter les min/max courants des
centres de faces pour déterminer la corde.

La fenêtre doit suivre les translations/rotations du volet. Avant codage,
choisir et documenter soit des coordonnées matérielles liées à des faces
de connectivité fixe, soit un repère local dont les dépendances géométriques
sont effectivement différentiées. Ces deux définitions ne sont pas
interchangeables. Tester l'invariance de la sélection sous mouvement rigide.
Une fenêtre fixe dans le repère global n'est pas admissible pour ce pilote.

Ne pas retirer tout le bord d'attaque pour supprimer le signal de fond.
Comparer fenêtres et capteur non masqué ; conserver le témoin de séparation
sur l'ensemble de la zone historique pour identifier les angles morts.

## Travaux et critères de passage

### C01 — Reproduction hors ligne et choix d'une définition

Étendre les outils d'audit existants, sans dupliquer leur lecture des champs.
Inventorier polaires codex, NLR +1/+2 et géométries perturbées disponibles.
Chaque ligne conserve modèle (SA natif ou SA-Fv3), maillage, branche,
incidence, temps et statut. Les familles ne partagent pas automatiquement
un seuil ; les incidences d'une géométrie ne sont pas des géométries indépendantes.

Calculer sur les mêmes états : témoin actuel ; seuil positif seul ; ajout
de tangente ; ajout de fenêtre. Inclure une comparaison tangente sans seuil
positif pour distinguer suppression du fond et apparition d'une alerte.
Exporter cartes par face, contributions par zone, fraction de faces dans
la transition de la sigmoid et poids total retenu. Rapporter le dénominateur
pour détecter un gain apparent dû au changement de surface sélectionnée.

Limiter l'exploration initiale à trois seuils × trois largeurs, sélectionnés
à partir des distributions de Cf avant examen des résultats comparatifs,
et deux fenêtres explicites plus le cas sans fenêtre. Archiver la grille
et toutes ses sorties, y compris les contre-exemples. Aucun ajustement du
seuil cas par cas. Réserver les états +2 complémentaires à l'évaluation
de transfert, sans les réutiliser pour annoncer une validation indépendante.

**Gate C01 :** série utilisateur reproduite ou écart expliqué ; définition
et unités figées ; signal pré-séparation situé dans une zone interprétable
et non entièrement dans des faces masquées ou saturées. Sinon, corriger
l'hypothèse avant rebuild. Ne pas attendre 14,1° pour cette étape.

### H01 — Facteur de forme indépendant, sans nouvelle CFD

Inventorier les champs volumiques U, p et le maillage au même temps.
Reconstruire/échantillonner sur une copie privée si nécessaire, sans solveur
primal. Pour chaque élément, choisir des stations dans son repère local,
échantillonner suivant la normale et projeter U sur la tangente.
Calculer, pour les états incompressibles exploitables :

\[
\delta^*=\int_0^\delta (1-u_t/U_e)\,dn,\quad
\theta=\int_0^\delta (u_t/U_e)(1-u_t/U_e)\,dn,\quad H=\delta^*/\theta.
\]

La détection du bord de couche limite doit être indépendante du seuil Cf.
Comparer l'estimation classique à une estimation tenant compte de la
variation de vitesse extérieure ; contrôler longueur de normale, résolution
et sensibilité de H à la position du bord. Une interpolation plus fine
ne corrige pas un maillage sous-résolu. Écarter les normales coupant une
autre paroi et signaler les profils contaminés par le sillage principal.

Sorties par station : profil brut, U_e, delta, delta*, theta, H, méthode,
résolution et statut. U_e ambigu, theta non positive ou intégrale non
stabilisée donnent `unresolved`, jamais un H forcé ou tronqué. Les champs
compressibles nécessitent les intégrales pondérées en densité et restent
hors du premier lot. Les états instationnaires ne fournissent que H instantané.

**Sortie H01 :** cartes H/Cf et cohérence ou désaccord physique. Aucun seuil
universel de H, aucune contrainte H dans l'adjoint, aucune CFD pour combler
les champs manquants dans ce lot. Un H indisponible ne bloque pas la
vérification numérique du capteur, mais limite l'interprétation physique.

### C02 — Implémentation, tests et rebuild isolé

Modifier `docker/separation_constraint/DAFunctionWallShearStressSoftplus.{C,H}`,
les options Python nécessaires et les outils d'audit. Réutiliser la
réduction MPI et la normalisation existantes. Tests ciblés : anciennes
options, signe/unités, limite CfThreshold=0 à normalisation/lissage
équivalents, stabilité numérique, paramètres invalides, orientation de
tangente, masque suivant le volet et dénominateur quasi nul.

Comparer l'ancien et le nouveau binaire sur des champs figés, options
historiques identiques. Seuil scalaire conservé :
`max(1e-8, 1e-6*abs(S_reference))`, sans relâchement après observation.
Comparer aussi nouveau C++ et reconstruction hors ligne sur les mêmes états,
et tester les sommes/réponses avec 1 et 8 rangs sans nouveau primal.
Une égalité scalaire n'établit pas l'égalité des dérivées.

Construire une nouvelle image depuis l'identité exacte de l'image active :
`sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb`.
Fournir explicitement `DAFOAM_BASE_IMAGE` au Dockerfile : son défaut actuel
est une autre base. Nouveau tag, aucun écrasement du tag de référence.
Enregistrer source/diff, parent, commandes, logs et digest final ; vérifier
que les bibliothèques originales **et ADR** sont reconstruites et chargées.

**Gate C02 :** tests pertinents et comparaisons scalaires passent ; modes
primal/AD identifiés ; aucun changement des anciennes réponses hors tolérance.
Exécuter `migration/check_project.sh` pour les modifications de code et
documenter séparément les erreurs préexistantes de fixtures FFD : ne pas
les présenter comme des succès ni les réparer hors périmètre.

### C03 — Pilote de gradients borné, un seul état de base

Choisir un état codex incompressible qualifié parmi les champs disponibles,
initialement 10° ou 10,5° après examen. Même géométrie, Mantle +1, SA-Fv3,
linearUpwindV, FFD séparé, rotations IDWarp désactivées et connectivité fixe.
Ne pas utiliser les états natifs NLR SA comme preuve de gradient DAFoam SA-Fv3.

Geler avant lancement un `pilot_plan.json` : image, entrées/empreintes,
scénario, branche et initialisation de chaque leg, paramètres du capteur,
plafonds candidats indépendants des résultats de dérivée, scalers, activité,
pas physiques réellement appliqués et budget. Reprendre le critère d'activité
du contrat existant (slack mis à l'échelle <= 0,05) en publiant les scalers.
Ne pas ajuster le plafond au seul état choisi pour le déclarer actif.
Un état loin de la limite fournit un smoke test, pas une qualification près
de la limite. Si aucun état disponible convient, arrêter ce choix et
documenter le plus petit calcul supplémentaire nécessaire.

| Direction | Trois pas initiaux proposés, à confirmer dans le plan gelé |
|---|---|
| AOA | 0,05 / 0,10 / 0,20° |
| mainShape[10] | 0,75 / 1,5 / 3 mm d'amplitude physique documentée |
| flapRotation | 0,0625 / 0,125 / 0,25° |
| flapTranslation y | 0,125 / 0,25 / 0,5 mm |

Vérifier géométrie, domaine de confiance et unités avant de figer ces pas.
Trois niveaux doivent rester en rapport deux ; aucun clipping silencieux.
Rapporter le déplacement de surface effectif, distinct de l'amplitude du DV.

Budget maximal initial : **30 résolutions primales, quatre seconds membres
adjoints**, pour un seul état/scénario :

- 24 primaux : quatre directions × trois pas × deux signes ; chaque leg
  repart du seed défini, sans chaînage opportuniste des signes.
- Une base depuis le seed et une répétition de base dans la tâche adjoint.
- Quatre legs de bruit : répéter les deux perturbations main10 de plus
  grande amplitude depuis le même seed, puis revenir à x0 depuis chacune.
- Quatre adjoints à la même base : deux réponses Cf et deux témoins.
  Mesurer CL sur les primaux ; ce lot ne qualifie pas son adjoint.

Ce budget suppose une seule préparation primale partagée par les quatre
seconds membres ; compter et annoncer tout primal additionnel imposé par
le framework avant lancement. Réutiliser un résultat seulement si toutes
les entrées et empreintes correspondent, pas parce que le nom du cas existe.

Commencer par bruit, base et main10, puis AOA et les deux mouvements de volet
si les étapes précédentes ne révèlent pas de désaccord net. Appliquer le
contrat de `post/topology/derivatives.py` : bruit mesuré et priors conservés,
troncature `(4/3)*abs(D(h)-D(h/2))`, couverture k=2, plafond relatif 5 %,
signal résolu et Taylor d'ordre 1,5–2,5 sur au moins deux pas résolus.
Le plus petit pas seul ne vérifie pas. Zéro variation mesurée ne signifie
pas incertitude nulle ; un signal noyé dans le bruit reste `inconclusive`.
Ne pas transplanter sans justification les priors d'une autre observable.

Arrêt primal diagnostique : résidu cible 1e-10, cap 24000, timeout 4 h par
résolution ; ces limites ne modifient pas le NLR 14,1° en cours. Enregistrer
résidus, continuité et stabilité des réponses. L'adjoint doit avoir un
statut explicite de convergence ; figer ses tolérances, cap et timeout
d'après la configuration réparée avant lancement. Aucun gradient sur un
état échoué, aucune adaptation automatique des caps pour obtenir un succès.

**Gate C03 :** résultats par réponse/direction, avec `verified`, `fail` ou
`inconclusive` et couverture réellement active. Un témoin historiquement
non qualifié reste rapporté séparément ; une régression introduite par le
nouveau code doit être expliquée. Échec systématique du nouveau gradient :
arrêter l'extension. La réussite ne qualifie ni flapShape, ni translation x,
ni directions combinées, ni deuxième incidence/scénario.

## Ressources, lancement et reprise

- jony3 uniquement pour rebuild/pilote. Préserver wingopt et le NLR 14,1°.
  Orchestra/HTCondor reste désactivé ; aucune file LUST relancée.
- Plafond de cette campagne : deux slots de huit CPU au total, incluant le
  NLR actif. Un build consomme le second slot ; pas de pilote simultané au
  build. Ce plafond ne garantit pas la disponibilité : inspecter les autres
  charges, mémoire, disque et inodes avant chaque lancement.
- Build initial : `DAFOAM_BUILD_JOBS=4`, quota <= 8 CPU, mémoire 16 GiB sans
  swap, deadline 12 h. Vérifier que le moteur de build applique réellement
  les limites ; sinon employer un conteneur de compilation explicitement
  limité. Ne pas conserver le défaut de 16 compilations parallèles.
- Pilote : un seul MPI-8, quota 8 CPU, mémoire 16 GiB sans swap. Deadline
  globale initiale 24 h ; le runner s'arrête même si les 30 primaux ne sont
  pas finis. Le temps par leg sert à estimer le coût restant, pas à promettre
  une campagne complète en une journée. Un OOM ou un timeout est un échec
  de budget/infrastructure, pas une conclusion physique.
- H et audit : hors solveur, threads limités et traitement séquentiel des
  champs volumineux ; utiliser les copies locales disponibles pour éviter
  de concurrencer jony3. « En parallèle » désigne deux volets indépendants,
  pas une autorisation à dépasser les ressources ou à lancer des sous-agents.
- Scripts autonomes, logs par étape, statuts atomiques, entrées hachées,
  sauvegarde incrémentale. Après chaque lancement long, confirmer le
  démarrage, documenter comment inspecter/reprendre, puis rendre la main.
  Reprise à la dernière étape vérifiée ; aucune réinitialisation destructive.

## Calibration ultérieure et lien au scénario de garde

À réception de 14,1° +2, vérifier arrêt, champs et branche avant analyse.
Un cap atteint ou une non-convergence ne constitue pas un label physique
de décrochage. Comparer les distributions, S_Cf, H disponible et CL avec
13,1° +2 ; publier la différence +1/+2 et le biais par rapport à l'expérience.
Ne pas relever un seuil pour compenser une CFD qui décroche trop tôt.
L'absence de label indépendant empêche de chiffrer un taux de faux négatifs.

Examiner notamment : séparation localisée diluée par la moyenne surfacique,
masque aveugle au bord d'attaque, faible Cf attaché pénalisé à tort et gain
de capteur obtenu en déchargeant l'élément ou en augmentant artificiellement
son frottement. H apporte un diagnostic complémentaire sur la même CFD,
pas une validation expérimentale indépendante.

Les plafonds finaux attendent ce contrôle et la validation sur géométries
réservées. L'intégration nominal + garde reste dans S04–S06 : alpha_guard =
alpha + 0,5° au départ, contraintes séparées main/flap, aucune différence
de CL ; point de garde non résolu = évaluation échouée sans gradient fabriqué.
La réussite de C03 n'autorise pas à omettre cette garde ni à démarrer une
optimisation. Snappy reste la référence de validation finale du projet.

## Livrables et ordre de reprise

| Ordre | Livrable | Dépendance 14,1° |
|---|---|---|
| 1 | Inventaire haché, reproduction Cf, comparaison des options, plan figé | Aucune |
| 2 | Profils et rapport H, couverture/manquants explicites | Aucune pour les états existants |
| 3 | Code optionnel, tests, image distincte, équivalence scalaire | Aucune ; gate C01 et ressources |
| 4 | Plan chiffré, pilote et classification des gradients | Aucune ; gate C02 et état qualifié |
| 5 | Contrôle +2, contre-exemples, proposition de plafonds et suite S04–S06 | Résultat évalué ou limite documentée |

Conserver le code dans les répertoires existants ; les gros champs et
résultats dans `studies/cfd_validity/results/cf_margin_20261208/` (ignoré
par Git), avec source manifest. Produire un rapport durable
`studies/cfd_validity/CF_MARGIN_AND_H_20261208.md` lorsque des résultats
existent, puis mettre à jour ce brief, le handoff et les décisions.
Ne pas créer de faux rapport de résultats au stade de la préparation.

L'estimation « environ un jour de code » reste un ordre de grandeur. Rebuild,
extraction H robuste et convergence près du décrochage ont des coûts distincts.
La sortie attendue du premier lot est une décision argumentée de poursuivre,
modifier ou abandonner ce capteur, avec limites de qualification explicites.

## Références techniques

- [DAFoam : ajout de fonctions et différentiation AD](https://dafoam.github.io/developer-guide-add-features.html).
  L'AD des dépendances effectivement implémentées ne dispense pas de vérifier
  les dérivées totales et la convergence des états.
- [Griffin, Fu & Moin, 2021 : bord de couche limite en écoulement hors équilibre](https://arxiv.org/abs/2010.14656).
  Référence pour la méthode d'extraction de H et ses limites de définition.

## État après la première session (8 décembre 2026)

| Lot | Statut | Résultat court |
|---|---|---|
| C01 | passé | série reproduite (0,0024 / 0,045 / 0,118 / 0,171 sans fenêtre) ; signal sur l'extrados aval ; fenêtres non retenues |
| H01 | terminé | H aval du principal 1,70 → 2,49 ; Cf = 1e-3 ↔ H ≈ 2,0–2,1 ; volet non exploitable |
| C02 | passé avec une réserve (1 rang ≠ 8 rangs, déjà dans l'ancienne image) | nouvelle image `…-gmsh-cfmargin-20261208` (`58f9c4090743…`), tag de référence intact |
| C03 | **terminé le 9 décembre** : gradients Cf à moins de 0,4 % des différences finies dans les directions à sensibilité notable ; décision « go » ; optimisation lancée (voir `HANDOFF.md`) | plan gelé `studies/cfd_validity/cf_pilot_plan.json` ; base 10,5°, seed = état de base convergé, plafonds pilotes 0,12 / 0,04 (choix de l'utilisateur) ; conteneur `codex-cf-pilot-20261208t172952z` |
| Calibration | en attente | NLR +2 / 14,1° à examiner ; aucun plafond proposé |

Définition figée pour le pilote : `measureMode=cfMargin`,
`directionMode=geometricTangent`, `CfThreshold=1e-3`, `CfWidth=3e-4`,
`CfReferencePressure=U∞²/2` (unités du solveur), masque d'extrados existant,
`chordwiseMask=none`. La fenêtre est codée comme option (repère local
différentié par moments d'aire) mais n'est pas utilisée.

Écarts par rapport au plan, à connaître :

- La grille n'est pas aveugle pour le point (1e-3 ; 3e-4) sur NLR +1
  linearUpwindV et la capture à 10°, déjà regardés avant le gel.
- Build par conteneur limité puis `docker commit`, et non par `docker build` :
  les limites de ressources sont ainsi vérifiables ; le Dockerfile reste la
  recette déclarative et exige toujours `DAFOAM_BASE_IMAGE` explicite.
- Une tentative de build et une tentative de comparaison ont été écartées
  (environnement chargé sous `errexit` ; conditions aux limites non
  recalculées après lecture). Leurs traces sont conservées, aucun résultat
  n'en est tiré.

**Décisions de l'utilisateur après ce lot (8 décembre, soir) :** l'objectif
est un outil qui fonctionne, pas une qualification sans fin. Mantle à
connectivité fixe devient le maillage de travail (+2 en contrôle, snappy pour
une seule vérification finale). Le pilote est la dernière porte avant une
optimisation bornée ; les sections « Calibration ultérieure et lien au
scénario de garde » et S04–S06 ne sont plus des préalables : la garde à
+0,5° n'est qu'un repli unique si la polaire de la forme optimisée montre une
perte de marge. Règle de passage, plafonds par polaire de la référence,
incidence libre et chaîne armée : voir `HANDOFF.md`.

Reprise : lire le rapport et l'entrée du handoff ; relire `status.json` du
pilote et de la chaîne, copier les résultats, rédiger la classification puis
le bilan de l'optimisation. Ne pas confondre le lancement avec un résultat.

