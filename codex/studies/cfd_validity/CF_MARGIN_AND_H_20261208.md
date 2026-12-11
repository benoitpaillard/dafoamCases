# Marge de Cf et facteur de forme H — résultats du 8 décembre 2026

Lot défini par [le brief Cf/H](../../docs/BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md).
Aucune résolution CFD, aucun adjoint et aucune optimisation dans ce lot :
analyse hors ligne d'états déjà sauvegardés, modification optionnelle de la
fonction C++, reconstruction isolée et comparaison sur champs figés.

## Résultat

- **C01 — passé.** Un seuil positif de frottement donne un signal avant la
  séparation, situé sur l'extrados aval, là où le capteur actuel reste muet.
  La série rapportée est reproduite. La fenêtre en corde n'apporte rien.
- **H01 — cohérent.** Le facteur de forme H, extrait indépendamment du seuil,
  croît de 1,7 à 2,5 sur l'aval du principal à l'approche du décrochage.
  Cf = 1e-3 correspond à H ≈ 2,0–2,1 sur toutes les familles examinées.
- **C02 — image construite, changement vérifié sur champs figés.** Anciennes
  réponses identiques au bit près entre les deux images ; nouveau mode à
  6e-9 de la reconstruction hors ligne. Une réserve : l'évaluation figée à
  1 rang diffère de celle à 8 rangs, déjà dans l'ancienne image.
- **C03 — terminé.** Les gradients adjoints des deux réponses Cf s'accordent
  avec les différences finies à moins de 0,4 % dans les directions à
  sensibilité notable ; une direction a demandé des pas plus petits (voir la
  section C03).

Aucun plafond n'est proposé. Le gradient de CL reste non qualifié.

## Définition retenue pour le pilote

Pour chaque élément : moyenne surfacique de
`sigmoid((CfThreshold − Cf_t)/CfWidth)`, pondérée par le masque d'extrados
lisse existant (pente 20), avec `Cf_t = (tau_body · t)/q_inf`.

| Paramètre | Valeur | Justification |
|---|---|---|
| `measureMode` | `cfMargin` | nouveau mode ; modes historiques inchangés |
| `directionMode` | `geometricTangent` | `t = n_solide→fluide × e_envergure`, du bord d'attaque vers le bord de fuite sur l'extrados ; supprime le fond de bord d'attaque |
| `CfThreshold` | 1e-3 | moitié du plancher attaché loin du décrochage (voir grille) |
| `CfWidth` | 3e-4 | classement des états insensible à ε/2 et 2ε |
| `CfReferencePressure` | U∞²/2 = 1250 m²/s² (cinématique) | ρU∞²/2 en compressible ; U∞ fixe dans ce lot |
| `chordwiseMask` | `none` | les fenêtres ne changent que le dénominateur |

S_Cf est une fraction lissée de faible frottement. Ce n'est ni une fraction
décollée ni une marge en degrés. Le `wallShearStress` natif porte le signe
opposé à la traction utilisée ici ; la conversion est testée.

## C01 — comparaison hors ligne

Entrées : 23 états incompressibles, 299 fichiers / 268 Mo copiés de jony3 avec
SHA-256 (`results/cf_margin_20261208/inputs/source_manifest.json`). Le cas
NLR +2 / 14,1° (arrêté puis repris) est exclu. Les labels sont ceux des
sources ; ce ne sont pas des labels physiques de décrochage.

| Famille | Modèle | Maillage | États | Rôle |
|---|---|---|---:|---|
| codex, captures 10° et 10,5° | DASimpleFoam, SA-Fv3 | Mantle +1 | 2 | exploration |
| NLR7301, trois schémas | simpleFoam natif, SA standard | Mantle +1 | 18 | exploration |
| NLR7301, linearUpwindV | simpleFoam natif, SA standard | Mantle +2 | 3 | transfert, réservé |

Grille figée dans `cf_margin_grid.json` avant son évaluation : seuils
5e-4 / 1e-3 / 2e-3, largeurs 1,5e-4 / 3e-4 / 6e-4, fenêtres `aft10` et
`aft50` plus le cas sans fenêtre. **Réserve :** le point (1e-3 ; 3e-4) avait
déjà été regardé sur la polaire NLR +1 linearUpwindV et la capture à 10° ; la
grille n'est donc pas aveugle pour ces états. Les états +2 n'avaient pas été
examinés.

Élément principal, définition retenue (colonnes de zone : contribution à S_Cf
par coordonnée de corde s ; « transition » : part de la surface pondérée dans
la transition de la sigmoid) :

| Géométrie | Maillage | Schéma | α | CL | Label source | Témoin | S_Cf | Zone 0,70–0,97 | Zone ≥ 0,97 | Transition | H aval (0,90–0,97) | Stations H résolues |
|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| NLR7301 | +1 | luv | 6 | 2.370 | converged | 0.0026 | 0.0024 | 0.0012 | 0.0011 | 0.000 | 1.70 | 426/487 |
| NLR7301 | +1 | luv | 10 | 2.793 | converged | 0.0032 | 0.0446 | 0.0301 | 0.0145 | 0.113 | 1.95 | 440/487 |
| NLR7301 | +1 | luv | 12 | 2.959 | converged | 0.0028 | 0.1178 | 0.0941 | 0.0237 | 0.189 | 2.23 | 442/487 |
| NLR7301 | +1 | luv | 13.1 | 3.027 | converged | 0.0064 | 0.1712 | 0.1444 | 0.0261 | 0.141 | 2.49 | 445/487 |
| NLR7301 | +1 | luv | 14.1 | 2.258 | not_converged | 0.4670 | 0.5717 | 0.2623 | 0.0006 | 0.087 | — | 28/487 |
| NLR7301 | +1 | luv | 15.1 | 2.267 | not_converged | 0.4012 | 0.4933 | 0.2638 | 0.0036 | 0.121 | — | 3/487 |
| NLR7301 | +1 | lust | 6 | 2.335 | converged | 0.0026 | 0.0024 | 0.0012 | 0.0013 | 0.000 | 1.68 | 363/487 |
| NLR7301 | +1 | lust | 10 | 2.773 | converged | 0.0032 | 0.0322 | 0.0200 | 0.0121 | 0.093 | 1.88 | 392/487 |
| NLR7301 | +1 | lust | 12 | 2.952 | converged | 0.0027 | 0.0897 | 0.0680 | 0.0217 | 0.163 | 2.09 | 403/487 |
| NLR7301 | +1 | lust | 13.1 | 1.941 | not_converged | 0.8519 | 0.8777 | 0.2695 | 0.0269 | 0.022 | — | 20/487 |
| NLR7301 | +1 | lust | 14.1 | 2.004 | not_converged | 0.5002 | 0.6937 | 0.1039 | 0.0218 | 0.268 | — | 91/487 |
| NLR7301 | +1 | lust | 15.1 | 1.869 | not_converged | 0.5532 | 0.7167 | 0.2269 | 0.0207 | 0.249 | — | 27/487 |
| NLR7301 | +1 | cubic | 6 | 2.372 | converged | 0.0028 | 0.0008 | 0.0004 | 0.0004 | 0.000 | 1.62 | 353/487 |
| NLR7301 | +1 | cubic | 10 | 2.794 | converged | 0.0032 | 0.0311 | 0.0110 | 0.0070 | 0.111 | 1.79 | 404/487 |
| NLR7301 | +1 | cubic | 12 | 2.915 | converged | 0.0380 | 0.2919 | 0.0819 | 0.0218 | 0.301 | 2.06 | 430/487 |
| NLR7301 | +1 | cubic | 13.1 | 1.938 | not_converged | 0.9077 | 0.9108 | 0.2695 | 0.0276 | 0.003 | — | 36/487 |
| NLR7301 | +1 | cubic | 14.1 | 2.138 | not_converged | 0.4326 | 0.4775 | 0.0011 | 0.0000 | 0.050 | — | 9/487 |
| NLR7301 | +1 | cubic | 15.1 | 2.130 | not_converged | 0.4098 | 0.5863 | 0.2692 | 0.0276 | 0.214 | — | 9/487 |
| NLR7301 | +2 | luv | 6 | 2.345 | converged | 0.0018 | 0.0009 | 0.0004 | 0.0005 | 0.000 | 1.66 | 914/974 |
| NLR7301 | +2 | luv | 10 | 2.788 | converged | 0.0019 | 0.0141 | 0.0081 | 0.0060 | 0.049 | 1.84 | 920/974 |
| NLR7301 | +2 | luv | 13.1 | 3.052 | converged | 0.0019 | 0.1121 | 0.0879 | 0.0239 | 0.182 | 2.20 | 924/974 |
| codex | +1 | linearUpwindV | 10 | 3.147 | arrêt résiduel | 0.0186 | 0.1004 | 0.0744 | 0.0260 | 0.069 | 2.42 | 368/414 |
| codex | +1 | linearUpwindV | 10.5 | 3.149 | arrêt résiduel | 0.0371 | 0.1184 | 0.0921 | 0.0263 | 0.069 | 2.62 | 369/414 |

![Capteurs, H aval et relation H–Cf](figures/cf_margin_h_20261208.png)

Lecture :

- **Série reproduite.** Sans fenêtre : 0,0024 / 0,0446 / 0,1178 / 0,1712 à
  6 / 10 / 12 / 13,1°. Avec la fenêtre `aft10` : 0,0026 / 0,0502 / 0,1329 /
  0,1932. La série rapportée (0,003 → 0,05 → 0,14 → 0,20) utilisait une fenêtre
  définie par l'étendue x des faces ; l'écart restant vient de cette
  coordonnée, non admissible dans le code C++.
- **Zone du signal.** Avant décrochage, il est porté par l'extrados aval
  (s = 0,70–0,97) plus un fond de bord de fuite d'environ 0,02. Aucune
  contribution du nez, fuite de l'intrados inférieure à 1e-5, pas de
  saturation (au plus 9 % de surface saturée à 13,1°).
- **Seuil ou tangente ?** La tangente seule, avec la sigmoid historique,
  supprime le fond (0,0000) mais ne donne aucune alerte. Le seuil seul, en
  projection écoulement libre, donne l'alerte avec un fond plus élevé à 6°
  (0,0081 contre 0,0024), dû au nez. Les deux sont donc utiles ensemble.
- **Fenêtres.** `aft10` et `aft50` multiplient S_Cf par 1,13 et 2,0 environ,
  exactement comme le dénominateur diminue (0,0996 → 0,0883 → 0,0492). Aucune
  information ajoutée : fenêtre non retenue.
- **Largeur.** À seuil 1e-3, les valeurs à 12° et 13,1° varient de moins de
  7 % entre 1,5e-4 et 6e-4 ; seule la valeur de fond à 6° change
  (0,0001 / 0,0024 / 0,0164). L'ordre des états est conservé sur toute la grille.
- **Seuil.** 2e-3 est déjà actif loin du décrochage (0,04 à 6°) ; 5e-4 alerte
  plus tard (0,01 à 10°).
- **Transfert +2.** Le capteur reste informatif (0,0009 / 0,0141 / 0,1121)
  alors que le témoin reste à 0,0018–0,0019. À 13,1°, S_Cf vaut 0,112 en +2
  contre 0,171 en +1 : la calibration dépend du maillage.

Contre-exemples et limites :

- **Pas de valeur de décrochage unique.** Le dernier état convergé avant la
  perte de portance porte S_Cf = 0,09 (LUST, 12°), 0,17 (linearUpwindV, 13,1°)
  et 0,29 (cubic, 12°), avec un pas d'incidence d'au moins 1°.
- **cubic à 12°.** S_Cf = 0,29 alors que H aval ne vaut que 2,06 : la
  contribution vient surtout de la zone s = 0,10–0,70 (0,19), avec un H
  maximal de 3,4 vers s = 0,22. Un capteur moyenné sur l'élément ne
  dit pas où se trouve le faible frottement.
- **Volet.** Sur NLR7301 le capteur du volet décroît quand l'incidence augmente
  (+1 : 0,012 → 0,0002 ; +2 : 0,033 → 0,0025) : le volet se décharge. Sur codex
  il vaut 0,039 à 10° et 0,024 à 10,5°. Son plafond ne peut pas être celui du
  principal, et son activité se joue à basse incidence.
- **Deux géométries, un niveau de maillage principal, lois de paroi
  (première cellule à y+ 50–90).** Rien ici ne valide un seuil.

## H01 — facteur de forme

Méthode (`h_factor_offline.py`) : pour chaque face d'extrados, profil brut des
valeurs aux centres des cellules rencontrées par la normale, sans
interpolation plus fine. Vitesse non visqueuse reconstruite par Bernoulli
(Griffin, Fu et Moin 2021), `U_I² = 2(P0_ref − p) − v_n²`, avec P0_ref le
maximum de pression totale sur la normale ; bord à `u_t/U_I = 0,99`.
Deux estimations : U_e constant (classique) et U_I(n) dans les intégrales.
Statut `unresolved` si moins de 8 cellules dans δ, bord absent ou en bout de
normale, θ non positif, couche non monotone (sillage ou jet confondu),
normale atteignant l'autre paroi, ou H variant de plus de 10 % entre les
niveaux de bord 0,98 / 0,99 / 0,995.

- **Principal.** 85 à 95 % des stations sont résolues sur les états convergés ;
  les stations non résolues sont celles du nez (couche trop mince pour 8
  cellules). Les deux estimations s'accordent à 1 % près.
- **H aval (s = 0,90–0,97).** NLR +1 : 1,70 / 1,95 / 2,23 / 2,49 à 6 / 10 / 12 /
  13,1°. NLR +2 : 1,66 / 1,84 / 2,20 à 6 / 10 / 13,1°. codex +1 : 2,42 à 10°
  et 2,62 à 10,5°.
- **Relation H–Cf.** Sur les stations résolues au-delà de s = 0,3 :

  | Famille | H à Cf = 5e-4 | H à Cf = 1e-3 | H à Cf = 2e-3 |
  |---|---:|---:|---:|
  | NLR7301 +1 linearUpwindV | 2,32 | 2,03 | 1,80 |
  | NLR7301 +2 linearUpwindV | 2,29 | 2,05 | 1,81 |
  | NLR7301 +1 LUST | — | 1,98 | 1,75 |
  | NLR7301 +1 cubic | 2,72 | 1,97 | 1,76 |
  | codex +1 | 2,32 | 2,08 | 1,83 |

  Le seuil Cf = 1e-3 revient donc, sur ces états, à compter la surface où
  H dépasse environ 2,0–2,1. H ne signale pas plus tôt que Cf : les deux
  observables sont liées par une courbe presque unique.
- **Volet.** 30 à 55 % de stations résolues en +2, moins en +1. L'amont est
  sous-résolu, l'aval est souvent confondu avec le sillage du principal (bord
  ambigu). H n'est pas un diagnostic utilisable du volet avec cette méthode.
- **États non convergés.** Presque aucune station résolue sur le principal :
  aucun H n'est publié pour eux.
- **Limites.** H est calculé sur la même CFD : c'est un diagnostic
  complémentaire, pas une validation expérimentale. La première cellule
  (y ≈ 1,9e-4 m sur codex) est reliée linéairement à la paroi dans les
  intégrales. P0_ref dépasse la pression totale amont de 1 à 5 % de q∞ près du
  pic de survitesse, ce qui est un défaut numérique des champs, pas de
  l'extraction. Instantanés uniquement.

## C02 — code, tests, image

Code : `docker/separation_constraint/DAFunctionWallShearStressSoftplus.{C,H}`.
Options absentes : même calcul qu'auparavant.

| Option | Ajout |
|---|---|
| `measureMode=cfMargin` | `CfThreshold` (≥ 0), `CfWidth` (> 0), `CfReferencePressure` (> 0) obligatoires, valeurs non finies refusées |
| `directionMode=geometricTangent` | refuse une paroi qui n'est pas une extrusion en envergure |
| `chordwiseMask=smoothWindow` | `chordWindowStart`, `chordWindowWidth`, `chordWindowEnd` facultatif |

La coordonnée de corde est un **repère local différentié** : centroïde et axe
principal des moments d'aire des faces de la fonction, recalculés sur le
maillage courant, `s = 1/2 + ξ/(√12 σ)`. Elle suit translation et rotation de
l'élément sans min/max des centres de faces. Sur les quatre éléments examinés,
s va de 0,02 à 1,00. Normales, aires, tangentes, centres et normalisation
restent des scalaires AD.

`runScript.py` : réponses `mainCfMargin` et `flapCfMargin` créées seulement si
`ENABLE_CF_MARGIN_RESPONSE=1`, avec `CF_MARGIN_THRESHOLD` et `CF_MARGIN_WIDTH`
obligatoires ; témoins `mainSeparation` et `flapSeparation` inchangés. Nouvelle
tâche `function_values` : évalue toutes les fonctions sur l'état lu sur
disque, dans les bibliothèques originale et ADR, sans primal ni adjoint.

Tests hors ligne (`post/test_cf_margin.py`, 15 tests) : équivalence avec
l'implémentation auditée, limite `CfThreshold=0`, signe et unités, orientation
de la tangente, invariance de la fenêtre sous mouvement rigide, paramètres
invalides, paroi non extrudée, dénominateur nul, stabilité numérique, H d'un
profil en loi de puissance, bord absent, sillage séparé ou confondu.

Image : conteneur de compilation limité (8 CPU, 16 Gio, sans swap, 4 jobs)
démarré depuis l'image active
`sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb`,
puis `docker commit` vers un **nouveau** tag après vérification. L'image
active avait elle-même été produite de cette façon.

- Nouveau tag : `dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208`,
  identifiant `sha256:58f9c4090743f977f0d77ce6de05af6fb21675e226fbbb885f4890b2354789db`.
  Le tag de référence n'est pas modifié.
- `libDASolver.so` et `libDASolverADR.so` recompilées et contenant le nouveau
  mode ; les deux modules Python se chargent. La bibliothèque ADF n'est pas
  reconstruite : elle ne contenait déjà pas cette fonction dans l'image active.
- Compilation incrémentale, environ 45 s. Une première tentative a échoué
  avant toute compilation (script d'environnement du fournisseur chargé sous
  `errexit`) ; aucune image n'en est sortie.
- Preuves : `results/cf_margin_20261208/build/` et, sur jony3,
  `/home/jony/dafoamRuns/codex_cf_margin_build_20261208T150205Z/`.

Contrôles du projet : `migration/check_project.sh` passe la compilation Python
et la syntaxe shell, puis s'arrête sur `post/test_apply_ffd_perturbation.py`
(3 erreurs). Lancés un par un, 37 scripts de test sur 39 passent ; les deux
échecs (`test_apply_ffd_perturbation.py`, `test_workflow_steps.py`) viennent
de fichiers FFD de fixtures absents, antérieurs à ce lot et non réparés ici.
Manifeste historique : 2 334 fichiers vérifiés.

### Comparaison sur champs figés

États : captures codex incompressibles à 10° (itération 8102) et 10,5° (8699),
copies privées dont l'état final sauvegardé devient l'état de départ. Tâche
`function_values`, ancienne puis nouvelle image, 1 et 8 rangs, un slot de
8 CPU, environ 12 minutes. Seuil conservé : `max(1e-8, 1e-6·|référence|)`.

| Contrôle | Valeurs | Échecs | Écart maximal |
|---|---:|---:|---:|
| Ancienne contre nouvelle image, options historiques, 8 rangs | 12 | 0 | 0 (identiques) |
| Bibliothèque originale contre ADR | 144 | 0 | 0 (identiques) |
| Nouveau C++ `cfMargin` contre reconstruction hors ligne | 16 | 0 | 6,2e-9 |
| `CfThreshold=0` et lissage historique contre le témoin | 4 | 0 | 0 (identiques) |
| 1 rang contre 8 rangs | 40 | **22** | 5,2e-4 (CL) |

- **Le changement de code ne modifie aucune ancienne réponse** : CL, CD,
  qualité de maillage et les deux témoins sont identiques au bit près entre
  les deux images.
- **Le nouveau mode reproduit la définition hors ligne** pour les quatre
  variantes testées (définition du pilote, projection écoulement libre,
  fenêtre, fenêtre avec fin), principal et volet, aux deux incidences.
  Valeurs du pilote à 8 rangs : principal 0,10039 (10°) et 0,11836 (10,5°) ;
  volet 0,03878 et 0,02416.
- **L'évaluation à 8 rangs reproduit le primal** : témoins à 2e-12 (10°) et
  5e-9 (10,5°) des scalaires enregistrés.
- **Le contrôle 1 rang / 8 rangs échoue, à l'identique dans l'ancienne
  image.** À 1 rang, CL vaut 3,146784 au lieu de 3,147266 (10°) et le témoin
  du principal 0,0370336 au lieu de 0,0370645 (10,5°). Un recalcul hors ligne
  des efforts à partir des fichiers redonne CL = 3,147266020 et
  CD = 0,076230452, c'est-à-dire l'enregistrement du primal et la valeur à
  8 rangs. L'écart à 1 rang est donc un défaut de l'évaluation figée en
  série, antérieur à ce lot ; il vaut environ 40 % de la part visqueuse de la
  portance, ce qui désigne le frottement pariétal (valeurs de paroi de `nut`
  après initialisation) sans que la cause soit établie.

**Gate C02 :** les comparaisons qui portent sur le changement passent. Le
contrôle 1 rang / 8 rangs ne passe pas et n'est pas imputable au nouveau code.
Conséquence pratique : n'utiliser `function_values` qu'à 8 rangs, comme les
captures, tant que ce point n'est pas expliqué. Une égalité scalaire
n'établit pas l'égalité des dérivées.

Une première exécution a été écartée : sans `updateStateBoundaryConditions()`
après la lecture, DAFoam réinitialise les conditions aux limites et les
valeurs ne correspondaient ni entre rangs ni au primal. Preuves :
`results/cf_margin_20261208/equivalence/` (`comparison.json`, journaux) et,
sur jony3, `/home/jony/dafoamRuns/codex_cf_equivalence_20261208T152106Z/`.

## C03 — pilote de gradients (8–9 décembre)

État de base : codex Mantle +1 à 10,5°, résidu 1e-10 ; chaque processus repart
des champs convergés de la base. 28 processus, 30 primaux, quatre adjoints
(586 / 593 / 587 / 558 itérations GMRES, tous convergés). Bruit mesuré sur les
retours à x0 : 2,3e-7 (Cf principal), 2,1e-7 (Cf volet), 1e-6 sur CL ;
répétitions depuis le même seed identiques au bit près.

Incident : la tâche adjointe a d'abord été tuée par la limite mémoire de
16 Gio du conteneur ; relance à 32 Gio avec le même plan gelé.

Adjoint contre différences finies centrées (trois pas en rapport deux) :

| Réponse | Direction | Adjoint | DF petit pas | DF pas moyen | DF grand pas | Écart au plus petit pas | Statut contrat 5 % |
|---|---|---:|---:|---:|---:|---:|---|
| mainCfMargin | mainShape[10] (/m) | -2.6071 | -2.607 | -2.6014 | -2.6013 | 0,00 % | inconclusive |
| flapCfMargin | mainShape[10] (/m) | 1.317 | 1.3191 | 1.3152 | 1.3216 | 0,16 % | inconclusive |
| mainSeparation | mainShape[10] (/m) | -1.6015 | -1.6033 | -1.5979 | -1.6096 | 0,12 % | verified |
| flapSeparation | mainShape[10] (/m) | 0.0045151 | 0.0045394 | 0.0045657 | 0.0048102 | 0,53 % | verified |
| mainCfMargin | incidence (/°) | 0.039808 | 0.039662 | 0.038932 | 0.037684 | 0,37 % | inconclusive |
| flapCfMargin | incidence (/°) | -0.025743 | -0.025728 | -0.025788 | -0.025527 | 0,06 % | inconclusive |
| mainSeparation | incidence (/°) | 0.046518 | 0.046226 | 0.045037 | 0.042836 | 0,63 % | inconclusive |
| flapSeparation | incidence (/°) | 0.00032018 | 0.00031999 | 0.00031853 | 0.00031401 | 0,06 % | verified |
| mainCfMargin | rotation volet (/°) | 0.00014299 | 0.0001204 | 0.000178 | 0.00014231 | 18,8 % | fail |
| flapCfMargin | rotation volet (/°) | 0.003215 | 0.0032203 | 0.003155 | 0.0031765 | 0,16 % | inconclusive |
| mainSeparation | rotation volet (/°) | -0.00024744 | -0.00027873 | -0.00020037 | -0.00025003 | 11,2 % | fail |
| flapSeparation | rotation volet (/°) | 0.00045041 | 0.00045047 | 0.00045019 | 0.00045022 | 0,01 % | verified |
| mainCfMargin | translation y volet (/m) | 0.069567 | 0.094498 | 0.15988 | 0.29672 | 26,4 % | fail |
| flapCfMargin | translation y volet (/m) | -7.9751 | -7.976 | -8.0237 | -8.0984 | 0,01 % | inconclusive |
| mainSeparation | translation y volet (/m) | 0.0058887 | 0.041801 | 0.13204 | 0.32312 | 85,9 % | fail |
| flapSeparation | translation y volet (/m) | -0.037214 | -0.037366 | -0.037968 | -0.039947 | 0,40 % | inconclusive |

Lecture :

- **Les deux réponses Cf s'accordent avec les différences finies à moins de
  0,4 % au plus petit pas dans les directions où elles ont une sensibilité
  notable** : forme du principal, incidence, et pour le volet ses deux
  mouvements.
- **Les statuts « inconclusive » du contrat à 5 % ne traduisent pas un
  désaccord.** Le plus petit pas ne peut pas « vérifier » faute d'estimation
  de troncature, et le test de Taylor sort de sa bande quand l'adjoint et les
  différences finies coïncident presque exactement.
- **Rotation du volet, réponses du principal :** sensibilité quasi nulle
  (1,4e-4 par degré) ; l'écart absolu de 2e-5 par degré est sans effet.
- **Translation y du volet, réponses du principal : c'est la ligne qui a
  déclenché le « no-go » de la règle de passage.** Les différences finies
  valent 0,0945 / 0,160 / 0,297 par mètre pour 0,125 / 0,25 / 0,5 mm ; l'erreur
  décroît à peu près comme h² et l'extrapolation de Richardson des deux plus
  petits pas donne 0,0727, à 4 % de l'adjoint (0,0696). La réponse est très
  courbée dans cette direction et les pas étaient trop grands : c'est une
  erreur de troncature des différences finies, pas une erreur de l'adjoint.
  La règle, écrite en erreur relative par pas, ne prévoyait pas ce cas.
  Quatre jambes ajoutées le 9 décembre avec deux pas plus petits, attente
  écrite avant l'exécution (environ 0,076 puis 0,071) : à 0,0625 mm la
  différence finie vaut **0,0728, à 4,4 % de l'adjoint**, comme prévu ; à
  0,03125 mm elle vaut 0,033, valeur dominée par le bruit (variation totale du
  capteur d'environ 2e-6, de l'ordre de la dispersion entre résolutions). La
  seconde attente n'est donc pas confirmée, et le bruit estimé sur les retours
  à x0 (2,3e-7) sous-évalue probablement la dispersion entre jambes. Avec la
  règle de passage inchangée (meilleur écart résolu ≤ 20 %), la décision est
  **go**. Cette sensibilité est de toute façon minuscule : 0,07 par mètre,
  soit 2e-4 sur toute la fenêtre de ±3 mm, 0,2 % du plafond.
- **CL (mesuré, sans adjoint dans ce pilote).** Le long de l'incidence, les
  différences finies valent −0,0087 / −0,0048 / +0,0020 par degré pour
  0,05 / 0,1 / 0,2°, alors que la polaire monte de 3,14890 à 3,15165 entre
  10,5° et 11° : CL ondule à l'échelle du dixième de degré, avec une amplitude
  de l'ordre de 1e-3. L'objectif de l'optimisation est donc bruité à ce
  niveau ; les deux contraintes Cf ne le sont pas.

Polaire de calibration (même maillage, chaque incidence depuis le seed à
10,5°, résidu 1e-8) :

| α | CL | Cf principal | Cf volet | Témoin principal |
|---:|---:|---:|---:|---:|
| 10,0 | 3,14720 | 0,1004 | 0,0388 | 0,0186 |
| 10,5 | 3,14890 | 0,1184 | 0,0242 | 0,0371 |
| 10,75 | 3,15018 | 0,1278 | 0,0183 | 0,0479 |
| 11,0 | 3,15165 | 0,1376 | 0,0133 | 0,0580 |
| 11,25 | 3,15076 | 0,1482 | 0,0093 | 0,0698 |
| 11,5 | 3,14323 | 0,1608 | 0,0061 | 0,0837 |
| 12,0 | 3,12931 | 0,1880 | 0,0026 | 0,1116 |

CL maximal à 11,0° ; plafond = valeur du capteur 0,5° avant, soit **0,1184**,
appliqué aux deux éléments. L'état de base à 10,5° est donc exactement sur la
contrainte du principal.

## Optimisation et polaire de la forme optimisée (9 décembre, état intermédiaire)

Optimisation sur Mantle +1 à connectivité fixe : maximiser CL, incidence
libre, les deux capteurs Cf ≤ 0,1184, résidu 1e-10. Après 9 itérations
(12 évaluations, toutes convergées), meilleur dessin admissible : évaluation 9,
**CL 3,3364 à 11,37°** contre 3,1489 à 10,5° au départ (+0,1875, +6,0 %),
capteurs à 0,1186 (principal) et 0,1182 (volet). CL est stable depuis
l'itération 4 et le dessin est sur les bornes de sa fenêtre (rotation du volet
+3°, translation ±3 mm, la moitié des points de contrôle en butée).

Polaire de ce dessin sur le même maillage, chaque incidence depuis l'état de
la référence, résidu 1e-8 :

| α | CL | Cf principal | Cf volet |
|---:|---:|---:|---:|
| 10,37 | 3,3196 | 0,0712 | 0,1905 |
| 10,87 | 3,3306 | 0,0929 | 0,1511 |
| 11,12 | 3,3334 | 0,1053 | 0,1338 |
| **11,37 (point de dessin)** | **3,3364** | 0,1186 | 0,1181 |
| 11,62 | 3,3380 | 0,1333 | 0,1032 |
| **11,87** | **3,3391 (maximum)** | 0,1495 | 0,0888 |
| 12,12 | 3,3390 | 0,1679 | 0,0750 |
| 12,37 | 3,3364 | 0,1894 | 0,0615 |
| 12,87 | 3,3206 | 0,2433 | 0,0357 |

Lecture, sur ce maillage et avec un pas de 0,25° :

- **Portance maximale 3,3391 contre 3,1517 pour la référence : +0,187, +5,9 %.**
- **Marge conservée :** le point de dessin est 0,5° avant le maximum de la
  forme optimisée, comme la référence (10,5° pour un maximum à 11,0°). C'est
  la marge qui avait servi à fixer le plafond.
- **Résultat indépendant du chemin :** la résolution depuis l'état de la
  référence redonne 3,33636 au point de dessin, contre 3,33640 dans
  l'optimisation.
- **Hors dessin :** en dessous du point de dessin le capteur du volet dépasse
  son plafond (0,19 à 10,37°) : le volet est plus chargé aux incidences plus
  faibles. Le plafond n'est tenu qu'au point de dessin.
- **Non établi :** contrôle Mantle +2, vérification snappy, dessin final (la
  polaire sera refaite sur le dessin final par l'étape armée).

## Bilan de l'outil : polaires sur Mantle +1 et +2 (9–10 décembre)

Optimisation arrêtée le 9 décembre sur décision de l'utilisateur (CL stable
depuis l'itération 4, dessin en butée de fenêtre). Dessin final retenu
(évaluation 15) : CL 3,3365 à 11,35°, pratiquement identique à l'évaluation 9
dont la polaire +1 figure ci-dessus. Contrôle +2 : maillage Mantle +2 de la
même géométrie (173 375 cellules), forme optimisée obtenue par la même
déformation FFD/IDWarp ; un balayage montant par forme, départ à froid puis
chaque incidence depuis la précédente, résidu 1e-7.

![Polaires de la référence et de la forme optimisée](figures/cf_tool_polars_20261209.png)

| Maillage | Forme | Point de dessin | CL au dessin | CL maximal | Incidence du maximum | Marge |
|---|---|---:|---:|---:|---:|---:|
| +1 | référence | 10,5° | 3,1489 | 3,1516 | 11,0° | 0,5° |
| +1 | optimisée | 11,37° | 3,3364 | 3,3391 | 11,87° | 0,5° |
| +2 | référence | 10,5° | 3,2278 | 3,2777 | 12,5° | 2,0° |
| +2 | optimisée | 11,35° | 3,3623 | 3,4295 | 13,35° | 2,0° |

Pas d'incidence : 0,25° en +1, 0,5° en +2. En +2, tous les points ont atteint
l'arrêt résiduel sauf le dernier de la forme optimisée (14,35°), au plafond de
12 000 itérations avec un CL oscillant entre 3,36 et 3,47 : non convergé,
au-delà du maximum.

**Conclusion, selon le critère fixé à l'avance :**

- **Portance maximale plus élevée sur les deux maillages** : +0,187 (+5,9 %) en
  +1 et +0,152 (+4,6 %) en +2. Au point de dessin : +0,188 et +0,134.
- **Marge conservée sur les deux maillages** : la forme optimisée garde la
  même distance entre son point de dessin et son maximum que la référence
  (0,5° en +1, 2,0° en +2).
- La contrainte de non-décrochage à adjoint remplit donc son rôle sur ce cas :
  l'optimiseur a gagné de la portance sans rapprocher le point de dessin du
  décrochage, avec un primal et trois adjoints par itération.

**Réserves :**

- **Le volet est le point faible.** En +2, au point de dessin, le capteur du
  volet de la forme optimisée vaut 0,31 (plafond 0,118 calibré en +1) et 21 %
  de son extrados est en cisaillement inversé, contre 7 % pour la référence à
  10,5°. Le plafond du volet était une hypothèse (même valeur que le
  principal) et il ne se transpose pas au maillage fin : le dessin charge le
  volet plus que ce que la contrainte voulait autoriser.
- **Les valeurs absolues dépendent du maillage** : la référence passe de
  3,152 à 3,278 de portance maximale et de 0,5° à 2,0° de marge entre +1 et
  +2. Le classement des deux formes et l'égalité des marges sont conservés ;
  les chiffres ne le sont pas.
- **Non fait :** vérification snappy unique ; un seul cas, une seule
  optimisation, RANS stationnaire ; aucun maximum global n'est revendiqué.

Tableau complet des 31 points : `results/cf_margin_20261208/chain/tool_polars_table.md`.

## Suite

1. **C03, en cours.** Plan gelé `cf_pilot_plan.json` : base 10,5°, seed =
   champs convergés de la base pour chaque processus, plafonds pilotes
   0,12 (principal) et 0,04 (volet) choisis par l'utilisateur comme hypothèses.
   30 primaux, 4 seconds membres (deux réponses Cf, deux témoins), 24 h,
   un MPI-8. Directions : main10, incidence, rotation et translation y du
   volet, trois pas en rapport deux. La phase 2 ne démarre que si la phase 1
   (base, bruit, adjoint, main10) ne montre pas de désaccord net sur
   `mainCfMargin`. Avec le plafond 0,12, le principal est actif (écart mis à
   l'échelle 0,014) ; le volet ne l'est pas (0,40) : sa réponse n'est pas
   testée près d'une limite. Inspection et reprise : voir `HANDOFF.md`.
2. **Calibration.** Reprendre l'évaluation de transfert quand NLR +2 / 14,1°
   sera terminé et examiné.
3. **Garde.** L'intégration nominal + garde reste dans S04–S06.

## Reproduire

```bash
python3 studies/cfd_validity/collect_cf_margin_inputs.py      # copie hachée depuis jony3
python3 studies/cfd_validity/cf_margin_offline.py evaluate    # C01
python3 studies/cfd_validity/h_factor_offline.py              # H01
python3 studies/cfd_validity/summarize_cf_margin.py           # tableau et figure
python3 post/test_cf_margin.py
```

Sorties sous `studies/cfd_validity/results/cf_margin_20261208/` (ignoré par Git) :
`c01/` (inventaire, grille, 1 748 lignes de capteurs, faces), `h01/` (stations,
profils bruts, résumé), `build/`, `equivalence/`.
