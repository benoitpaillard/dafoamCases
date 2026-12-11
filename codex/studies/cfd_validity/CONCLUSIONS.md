# Validité physique de la CFD de `codex` — constat du 4 décembre 2026

> **Capture incompressible et contrôle +2 — 8 décembre 2026.** La capture
> codex à 10° atteint CL=3,14726602 au résidu 9,99e-11. Après correction de
> l'arrondi de densité dans l'extracteur, champs et scalaires de séparation
> concordent à 1,19e-13 près, sans refaire de CFD. NLR7301/+2 à 13,1° donne
> CL moyen=3,052448 et S principal=0,00193561, contre 3,027326 et 0,00641070
> sur +1. Le plafond reste à calibrer ; ni ces valeurs ni le label CL source
> ne qualifient les gradients. Le point 14,1°/+2 reste arrêté sur demande et
> les quatre LUST suivants n'ont pas démarré. [Bilan détaillé](STALL_FIELD_AUDIT_20261208.md).

> **Audit pariétal S02 — 8 décembre 2026.** [27 états extraits et comparaison
> scalaire DAFoam](STALL_FIELD_AUDIT_20261208.md). L'extraction reproduit un état
> compressible sauvegardé à 1e-11 près, sans résolution CFD supplémentaire.
> Le biais de projection au bord d'attaque est mesuré ; l'indicateur actuel
> est conservé. Les seuils de non-décrochage restent à calibrer et aucun
> gradient n'est certifié par cet accord sur les valeurs.

> **Mise à jour de qualification — 8 décembre 2026.** Les statuts « vérifié »
> des comparaisons adjoint/DF historiques ci-dessous provenaient de scripts
> sans troncature ni test de Taylor. Ils sont remplacés par
> [la reclassification complète des formules](STALL_RECLASSIFICATION_20261208.md).
> À 10°, les séparations passent plusieurs contrôles numériques, mais la
> séparation du volet en incidence échoue. À 9°, la séparation du principal
> selon main10 échoue et sa dérivée en incidence reste non concluante.
> Les gradients CL restent non qualifiés. Les départs/répétitions des pilotes
> ne reproduisent pas le contrat T07 : aucun succès numérique ne constitue une
> certification complète. Les valeurs brutes historiques sont conservées.
> Le limiteur reste une cause suspectée, non isolée ; CD ne prouve pas les
> partielles de CL. La comparaison NLR7301 ne valide pas le signe d'une
> sensibilité de forme sur codex. Le travail autorisé est décrit dans le
> [brief d'exécution](../../docs/BRIEF_20261208_STALL_CONSTRAINT_EXECUTION.md).

## Conclusion

La référence du 5 octobre (CL 3,3947 à 14,82°, marge +0,029, 17 096 cellules)
n'est pas une solution physiquement validée. Elle dépend à la fois du domaine,
trop petit, et du maillage snappy de base. Dès qu'on agrandit le domaine ou
qu'on raffine le maillage, l'élément principal décroche à 14,82° et le CL tombe
vers 2,1–2,6. Les calculs instationnaires dans le domaine de ±100 m confirment
cet état décroché.

Avec un domaine de ±100 m et le maillage le plus fin utilisable (décalage +1),
le maximum local de CL en RANS stationnaire se situe vers 9–10° :

- CL ≈ 3,29 avec snappy ;
- CL ≈ 3,13–3,16 avec Mantle.

Ces valeurs sont locales, pour cette géométrie figée et ce solveur. Elles ne
constituent pas un maximum physique global.

L'écart d'environ 4 % entre les deux mailleurs à +1 est l'incertitude de
maillage qu'on peut afficher aujourd'hui. Le niveau +2 aurait permis de la
réduire, mais le solveur stationnaire y diverge avec les deux mailleurs (voir
plus bas).

Conséquences pratiques :

- ne pas présenter 3,39 comme une portance maximale ;
- ne pas relancer d'optimisation dans le domaine d'origine avec le maillage
  snappy de base ;
- un futur cadre d'évaluation devra au minimum utiliser un domaine de ±100 m et
  le maillage +1. Le choix du mailleur de référence reste ouvert : snappy reste
  la référence active tant que l'utilisateur n'en décide pas autrement.

## Cadre commun

- Géométrie : candidat du 5 octobre
  (`handoff_20261009/restart/snappy_control_20261005/candidate`), inchangé.
- Modèle de production pour tous les cas DAFoam :
  - `runScript.py -task run_model`, `DARhoSimpleFoam`, SpalartAllmarasFv3,
    `nutUSpaldingWallFunction` ;
  - 50 m/s, corde 1 m, A_ref 0,1 m² ;
  - frontière `inout` : U en `inletOutlet`, p fixée.
- Image exacte `dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh`
  (`9ad739b9ae4c`), sur jony3.
- Arrêt sur résidu (`PRIMAL_STOP_POLICY=residual`). Plafond de 8 000
  itérations, porté à 16 000 pour les essais à +2.
- Initialisation : champs du 5 octobre projetés par `mapFields`
  (`cellPointInterpolate`).
- Chaque point de polaire calcule aussi sa sonde à α−1. La marge vaut
  CL(α) − CL(α−1).
- Statuts :
  - `ok` : résidu convergé ;
  - `cap` : plafond atteint sans convergence des résidus, alors que DAFoam
    accepte le calcul si le résidu minimal est sous 1e-5 ; le CL est souvent
    stable, mais il n'est pas certifié ;
  - `nc` : pas de solution stationnaire, CL donné en plage sur la fin du calcul.
- Mailleurs :
  - **snappy** : famille de raffinement de `mesh/snappy_refinement.py`
    (décalages −1, 0, +1, +2) ;
  - **Mantle** : prototype `sfhm2d_v7` via `studies/mesh_study/mesh_mantle.py`
    et `mantle_family.py`. Le décalage k divise par 2^k la taille en paroi, la
    première cellule, l'épaisseur de couche, la bande de sillage et le
    gradient de taille.
- Domaines agrandis :
  - snappy : blocs `blockMesh` gradués autour du bloc de référence (8–12 × ±6 m) ;
  - Mantle : anneau `blockMesh` raccordé par `stitchMesh -perfect`.

## Ce qui a été vérifié

### Reproduction

- `g0_bundle`, l'état exact du 5 octobre, donne CL 3,3946921, soit
  ΔCL = −1,1e-6.
- Le maillage snappy régénéré est identique octet pour octet, et `g1` donne le
  même CL.
- Le solveur natif rhoSimpleFoam, avec le SpalartAllmaras standard, retrouve
  aussi 3,3946 (`nat_orig_io`).

### Domaine, à 14,82°

| Frontières | snappy base | Mantle base |
|---|---|---|
| ±6 m (origine) | 3,395 `ok`, décollement 0,6 % | 2,906 `cap`, décollement 12 % |
| ±25 m | 2,55–2,57 `nc`, décollement 40 % | 2,26–2,33 `nc`, décollement 54 % |
| ±50 m | 2,29–2,37 `nc` | 2,15–2,32 `nc` |
| ±100 m | 2,13–2,26 `nc`, décollement 60 % | 2,22–2,46 `nc` |
| ±200 m | 2,19–2,39 `nc` | 2,23–2,51 `nc` |

Dès ±25 m, l'élément principal décolle sur 40 à 60 % de sa corde, et aucun
domaine agrandi ne donne de solution stationnaire.

Le petit domaine bride donc artificiellement l'écoulement et le maintient
attaché. On ne peut pas ajuster de loi en 1/L sur des cas non convergés.

### Raffinement, à 14,82°

| Maillage | Domaine d'origine | ±100 m |
|---|---|---|
| snappy −1 | 2,216 `ok`, décollement 51 % | 2,05–2,07 `nc` |
| snappy base | 3,395 `ok` | 2,13–2,26 `nc` |
| snappy +1 | 3,010 `cap`, marge −0,18, décollement 11 % | 2,64–2,78 `nc` |
| snappy +2 | diverge | diverge |
| Mantle −1 | plante : une cellule en pointe de flèche au bord de fuite émoussé du principal | plante, même cause |
| Mantle base | 2,906 `cap` | 2,22–2,46 `nc` |
| Mantle +1 | diverge | diverge |

Seul le maillage snappy de base, dans le domaine d'origine, tient l'écoulement
attaché à 14,82°.

### Polaire de 8 à 13°

Le graphique correspondant est `figures/polar_8_13.png`.

Domaine d'origine (±6 m) :

| α | snappy base | snappy +1 | Mantle base | Mantle +1 |
|---:|---:|---:|---:|---:|
| 8 | 2,986 | 2,960 | 2,891 | 2,892 |
| 9 | 3,063 | 3,039 | 2,973 | 2,969 |
| 10 | 3,137 | 3,113 | 3,052 | 3,035 |
| 11 | 3,206 | 3,179 | 3,125 | 3,081 `cap` |
| 12 | 3,270 | 3,231 | 3,176 | 3,103 `cap` |
| 13 | 3,327 | 3,253 `cap` | 3,129 (marge −0,047) | 3,114 `cap` |

Domaine ±100 m :

| α | snappy base | snappy +1 | Mantle base | Mantle +1 |
|---:|---:|---:|---:|---:|
| 8 | 3,284 | 3,248 | 3,191 | 3,126 `cap` |
| 9 | 3,352 | 3,291 | 3,216 (marge +0,025) | 3,144 `cap` |
| 10 | 3,409 | 3,274 `cap` (marge −0,017) | 3,098 `cap` (marge −0,12) | 3,155 `cap` (marge +0,011) |
| 11 | 3,446 (marge +0,037) | — | 3,001 `cap` | — |
| 13 | 2,881 `cap`, décollement 19 % | — | `nc` | — |

Les cas sans mention sont `ok`. À 17 et 19°, aucun cas n'a de solution
stationnaire, dans aucun domaine et avec aucun des deux mailleurs.

- **Le grand domaine relève la portance en régime attaché.** À 8°, le CL passe
  de 2,99 à 3,28 avec snappy et de 2,89 à 3,19 avec Mantle, soit environ
  +10 %. En même temps, le décrochage arrive plus tôt.
- **Mantle est le moins sensible au maillage à basse incidence.** Entre base et
  +1, dans le domaine d'origine, ΔCL vaut 0,001 à 8° et 0,004 à 9°. Avec
  snappy, il vaut environ 0,025.
- **Les deux mailleurs ne convergent pas vers la même valeur.** À +1, snappy
  reste au-dessus de Mantle d'environ 0,07 (2,3 %) dans le domaine d'origine,
  et de 0,12 à 0,15 (4 %) dans le domaine ±100 m.
- **Le pic de snappy base dans le grand domaine (3,45 à 11°) dépend du
  maillage.** En +1, snappy plafonne à 3,29 vers 9–10°. Les trois autres
  maillages placent le maximum vers 9–10°.
- **Mantle converge moins bien en stationnaire.** Dans le domaine ±100 m en
  +1, tous ses cas atteignent le plafond, même à 8°, alors que le CL est
  stable.

### Condition de frontière

Condition `freestream` (vitesse et pression de champ lointain) au lieu de
`inletOutlet` avec pression fixée, dans le domaine d'origine, solveur natif :

- snappy : CL 3,395 → 3,356 et CD 0,300 → 0,242 ;
- Mantle : CL 2,898 → 2,764.

La condition de frontière modifie surtout la traînée. Elle ne remplace pas
l'agrandissement du domaine.

### Instationnaire, à 14,82°, domaine ±100 m

Solveur rhoPimpleFoam natif, SpalartAllmaras standard, 0,4 s, soit environ 20
temps convectifs, à partir de l'état stationnaire non convergé :

| Maillage | Évolution de CL | Moyenne sur la 2ᵉ moitié | Écart-type | CD |
|---|---|---:|---:|---:|
| snappy +1 | 2,78 → 2,39, stabilisé de 0,34 à 0,40 s | 2,42 | 0,037 | ≈ 0,26 |
| Mantle base | 2,10–2,17 | 2,12 | 0,016 | ≈ 0,34 |

Aucune oscillation périodique n'est visible à cet échantillonnage. Les deux
calculs confirment un élément principal décroché. Ils ne sont pas au même
niveau de maillage, donc ils ne comparent pas les mailleurs. Une durée plus
longue serait nécessaire pour exclure une dérive lente.

### y+ et extrados

Ces observations portent sur 14,82° et 13°, dans le domaine d'origine.

- **Première cellule en paroi.** Avec snappy, celle de l'extrados du volet est
  épaisse (y+ de 150 à 165), parce que les couches y sont minces ou effondrées.
  Avec Mantle, elle est régulière (y+ de 50 à 90).
- **Décollement à 14,82°.** Mantle et snappy +1 montrent le même bulbe
  décollé, de x ≈ 0,68 jusqu'au bord de fuite du principal, avec un y+
  d'environ 1 vers x/c ≈ 0,87. snappy base reste attaché. À 13°, aucun
  maillage ne décolle.
- Figures : `figures/yplus_profiles_aref.png`, `figures/extrados_aref.png`.

### Niveau +2 : le solveur stationnaire diverge

À +2 (domaine ±100 m, 8 à 10°), tous les essais divergent avant environ 130
itérations :

- le maillage snappy +2 (178 732 cellules), aux trois angles ;
- trois variantes de maillage snappy :
  - qualité plus stricte : concavité 50, non-orthogonalité 55, lissage 10 ;
  - 5 couches au lieu de 3 ;
  - les deux à la fois ;
- un maillage Mantle +2 sain (173 375 cellules, raccord à l'anneau correct) ;
- sur snappy +2, avec le solveur natif à 8° :
  - correction de non-orthogonalité, gradient limité ;
  - relaxation divisée par trois, convection d'ordre 1 ;
  - sans loi de paroi, mode transonique ;
  - départ d'un champ uniforme.

Borner la pression permet d'atteindre 300 itérations, mais les coefficients
deviennent absurdes (CD ≈ −7) : les bornes masquent l'explosion sans
l'empêcher.

Signature de la divergence :

- une onde de pression naît vers x ≈ 0,6 sur l'extrados du principal, à 2 à
  15 mm de la paroi ;
- elle remonte vers le bord d'attaque en doublant d'amplitude toutes les 10
  itérations ;
- le solveur finit par planter dans la loi de paroi de Spalding.

Les deux mailleurs divergent de la même façon. Le défaut tient donc au solveur
compressible stationnaire à cette finesse (première cellule de 0,19 mm,
cellules d'environ 1 mm en paroi, survitesse à Mach 0,5), pas à snappy.

Les divergences de Mantle +1 à 14,82°, et de `m_nat_d100_p1`, pourraient avoir
la même origine. Elles avaient été attribuées à un sillage instationnaire ;
cette attribution est à revoir.

## Suite du 5 décembre 2026 : incompressible, résidu `Uz`, nombre d'itérations

Calculs sur jony1, image exacte `9ad739b9ae4c`. Domaine ±100 m, 8°,
Spalart–Allmaras standard, ν = μ/ρ = 1,4605e-5 m²/s (même Reynolds que la
production).

### Incompressible : plus de divergence à +2, et les mailleurs se rejoignent

| Maillage | Compressible (DAFoam, SA Fv3) | Incompressible (`simpleFoam`, SA) |
|---|---|---|
| snappy +1 | 3,248 | non calculé |
| Mantle +1 | 3,126 (`ok`, 9 578 itérations) | 3,108 |
| snappy +2 | diverge | 3,076 |
| Mantle +2 | diverge | 3,071 |

- **L'écart entre mailleurs se referme.** Il passe de 4 % à +1 à 0,2 % à +2.
  snappy perd environ 5 % entre +1 et +2, Mantle 1,2 % : Mantle est le plus
  proche de la convergence en maillage.
- **À +2, le CL converge mais les résidus stagnent.** Le CL est figé à 1e-6
  près dès 8 000 itérations, tandis que les résidus stagnent vers 4e-7
  (pression) et 5e-8 (vitesse).
- **La compressibilité pèse −0,6 % sur le CL** de Mantle +1 à 8°. Ce n'est
  mesuré qu'à cet angle ; près du CL maximal, l'effet peut être un peu plus
  grand.

### Résidu de `Uz` : sans effet sur la production

- **Côté DAFoam.** Pour une grandeur vectorielle, DAFoam retient la médiane des
  trois composantes du résidu (`DAUtility.C`, `primalResidualControl`).
  D'après le commentaire du code, c'est fait exprès pour les cas 2-D avec plans
  de symétrie. La production n'a donc jamais été affectée.
- **Côté OpenFOAM natif.** Le critère `residualControl` inclut `Uz`, dont le
  résidu relatif ne descend jamais, et les calculs natifs ne s'arrêtaient
  jamais. Passer les faces z en `empty` (2-D vrai) corrige le critère et ne
  change pas le CL : 3,10824 contre 3,10823.
- **Le 2-D vrai coûte 5,5 fois moins cher par itération.** Mesuré seul sur la
  machine : 89 s contre 489 s pour environ 4 000 itérations, sur 6 rangs.
  Reste à vérifier que DAFoam, et en particulier son adjoint, accepte les
  faces `empty`. Son code ne les refuse nulle part, mais le test n'est pas
  fait.

### Pourquoi environ 4 000 itérations

Incompressible, critère 1e-7 sur la vitesse, la pression et `nuTilda` :

| Expérience | Itérations | Temps (6 rangs) | CL |
|---|---:|---:|---:|
| SIMPLE p 0,3 / U 0,7 / `nuTilda` 0,7, Mantle +1, départ des champs du 5 octobre | 3 979 | 89–125 s | 3,1082 |
| idem avec les relaxations de production (p 0,15 / U 0,4 / `nuTilda` 0,35) | ≈ 11 000 | — | 3,1110 |
| SIMPLEC, relaxations 0,9 | ne converge pas (≈ 3e-7) | — | 3,1062 |
| solveur `nuTilda` à 4 balayages | 3 956 | 89 s | 3,1082 |
| redémarrage 8° → 9° depuis la solution convergée | 2 663 | 81 s | 3,1318 |
| maillage Mantle de base, ±100 m | 2 071 | 21 s | 3,1376 |
| maillage Mantle de base, ±25 m | plafonne à 1e-6 (`nuTilda`) | — | 3,0834 |

- **Le nombre d'itérations double quand on raffine d'un niveau** (2 071 →
  3 979), avec le même anneau extérieur. C'est le comportement connu d'un
  SIMPLE ségrégé sous-relaxé : les erreurs à grande échelle s'amortissent de
  plus en plus lentement à mesure que le maillage s'affine. On peut s'attendre
  à environ 8 000 itérations à +2.
- **Le grand domaine n'est pas en cause.** Le domaine ±25 m ne converge pas
  plus vite ; il plafonne même, probablement à cause des va-et-vient de la
  condition `inletOutlet` là où le sillage sort.
- **Où le résidu traîne.** La carte des résidus montre qu'il se concentre
  d'abord dans le sillage proche (x = 2 à 5 m), puis dans les grandes cellules
  de l'anneau en aval (x ≈ 90 m). Le CL, lui, est figé bien avant.
- **Les leviers essayés.** Des relaxations plus fortes divisent le nombre
  d'itérations par environ 3. Au-delà de 0,7, SIMPLEC plafonne. Le solveur
  linéaire de `nuTilda` n'est pas le facteur limitant.
- **Un pas d'optimiseur ne repart pas de zéro, mais coûte encore cher.** Un
  changement d'incidence d'un degré coûte encore environ 2 700 itérations,
  parce que tout le sillage doit être transporté de nouveau.
- **Conséquence pratique.** Avec le 2-D vrai et ces relaxations, un calcul
  primal Mantle +1 convergé à 1e-7 coûte environ 1,5 minute sur 6 rangs. Le
  nombre d'itérations n'est plus un problème de temps. Il en reste un
  d'algorithme (SIMPLE ségrégé), sans incidence sur la qualité de l'adjoint,
  pourvu que le primal soit convergé.

## Polaire incompressible 9–13° et choix du maillage (5 décembre 2026)

Conditions : DASimpleFoam (incompressible) ou `simpleFoam` natif en 2-D vrai,
SA, ±100 m en anneau, U0 = 50 m/s. Départ à froid. Serveur jony1, 6 rangs.

DAFoam de production sur Mantle +1 (63 475 cellules), sonde à α−1 incluse,
statut `ok` et arrêt sur résidu pour tous les angles :

| α | CL | CL(α−1) | marge | séparation principal | itérations |
|---|---|---|---|---|---|
| 8 | 3,1098 | 3,0580 | +0,052 | 0,003 | 3984 + 2107 |
| 9 | 3,1336 | 3,1099 | +0,024 | 0,004 | 4295 + 2443 |
| 10 | 3,1468 | 3,1338 | +0,013 | 0,019 | 4455 + 2583 |
| 11 | 3,1512 | 3,1468 | +0,004 | 0,058 | 4570 + 2457 |
| 12 | 3,1287 | 3,1508 | −0,022 | 0,112 | 4597 + 2515 |
| 13 | 3,0331 | 3,1287 | −0,096 | 0,186 | 7237 + 3722 |

Le champ `solver` des `result.json` porte encore l'étiquette fixe
« DARhoSimpleFoam » de `run_study.sh`. Le `logs/flow_model.json` de chaque
cas confirme DASimpleFoam.

`simpleFoam` natif en 2-D vrai, CL :

| α | Mantle +1 | Mantle +2 | snappy +2 | Mantle +2 / +1 |
|---|---|---|---|---|
| 9 | 3,1314 | 3,1414 | 3,0850 | +0,3 % |
| 10 | 3,1442 | 3,2002 | 3,0923 | +1,8 % |
| 11 | 3,1487 | 3,2453 | 3,10–3,12 (oscille) | +3,1 % |
| 12 | 3,1255 | 3,2724 | 3,0537 | +4,7 % |
| 13 | 3,0254 | 3,2630 | 2,9600 | +7,9 % |

- Mantle +1 converge à 1e-7 en 4300 à 6600 itérations. Les cas +2 atteignent
  le plafond de 12 000 itérations sans 1e-7. Leur CL est pourtant stable à
  1e-4 près sur les 2000 dernières itérations, sauf snappy +2 à 11°, qui
  oscille entre 3,088 et 3,117.
- DAFoam et natif s'accordent sur Mantle +1 à 0,1–0,25 % près.

Lecture :

- Le maximum de portance n'est pas convergé en maillage.
  - Mantle +1 plafonne vers 11° à 3,15.
  - Mantle +2 plafonne vers 12° à 3,27 (+4 %), avec un décrochage plus tardif
    et plus doux.
  - snappy +2 plafonne vers 11° à 3,11.
- À +2, les deux mailleurs s'accordent à 8° (3,071 contre 3,076) mais
  s'écartent de 5 à 10 % au-delà de 10°. La séparation SA sur le principal
  dépend de la topologie proche paroi, pas seulement de la finesse.
- Aucun niveau ne fournit donc un CLmax « juste ». Mantle +1 en donne une
  estimation basse et prudente, avec une marge qui s'annule entre 11 et 12°.

## Pilote adjoint contre différences finies (5–6 décembre 2026)

Conditions : Mantle +1, ±100 m, DASimpleFoam, α = 10°, sonde à 9°, FFD séparé,
IDWarp sans rotations, arrêt sur résidu 1e-8, 8 rangs sur jony3. Dérivées
centrées. Le bruit u_R est mesuré entre le point de base à froid et sa
répétition à chaud. Critère du dépôt : k = 2, plafond de 5 %. Script :
`pilot_compare.py`.

| sortie | variable | adjoint | DF | écart | 2u_D/\|D\| | statut |
|---|---|---|---|---|---|---|
| CL | mainShape[10] (3 mm) | 0,8810 /m | 0,9288 | 5,1 % | 2,5 % | non conclusif |
| CL | mainShape[10] (1,5 mm) | 0,8810 | 0,9260 | 4,9 % | 5,1 % | non conclusif |
| CL | AOA | 0,01034 /° | 0,00826 | 25 % | 4,2 % | **échec** |
| CL | rotation volet | 0,01914 /° | 0,01943 | 1,5 % | 1,4 % | vérifié |
| sép. principal | mainShape[10] | −0,754 | −0,767 / −0,760 | 1,8 / 0,8 % | ≤ 0,8 % | vérifié |
| sép. principal | AOA | 0,02843 | 0,02867 | 0,8 % | 0,2 % | vérifié |
| sép. volet | mainShape[10], rotation | | | 0,3–3,9 % | ≤ 0,9 % | vérifié |
| sép. volet | AOA | −9,4e-5 | −1,44e-4 | 35 % | 1,4 % | échec (pente faible) |
| marge | mainShape[10] | −0,050 | +0,193 / +0,273 | signe opposé | 12–17 % | **échec** |
| marge | AOA | −0,00663 | −0,00795 | 17 % | 4,4 % | **échec** |
| marge | rotation volet | −0,00461 | −0,00248 | 86 % | 11 % | **échec** |

CL de la sonde, déduit (CL − marge) : adjoint 0,931 /m contre 0,736 en DF sur
mainShape[10] (+26 %), 0,0170 contre 0,0162 /° sur l'AOA, 0,0238 contre
0,0219 /° sur la rotation.

Bruit : u_R = 5e-5 sur CL et sur la marge, 7e-6 sur la séparation du principal.
Les six adjoints convergent (GMRES 498 à 525 itérations, tolérance relative 1e-6).
L'adjoint de nonOrtho a un second membre nul.

Lecture :

- Les dérivées des séparations sont justes. Le chemin état → adjoint →
  géométrie et AOA fonctionne donc.
- Les dérivées du CL sont biaisées.
  - Sur mainShape[10], l'adjoint est 5 % sous les DF, comme au T09 d'octobre
    (compressible, snappy : 5,4–5,8 %). Le biais est donc reproductible, pas du
    bruit.
  - Sur l'AOA, l'écart atteint 25 %.
- Le CL de la sonde est le plus faux : +26 % sur mainShape[10]. La marge de
  décrochage, petite différence entre deux CL, en hérite (signe opposé). Le
  gradient de la contrainte de marge n'est pas utilisable en l'état.
- Piste principale : un mélange entre scénarios dans les produits du CL (angle,
  direction de portance, état ou préconditionneur partagés), malgré le
  correctif `dafoam_context`. La séparation ne dépend pas de la direction de
  portance, ce qui expliquerait qu'elle passe.

Deux défauts d'outillage corrigés en route :

- la tolérance de résidu de la politique d'arrêt était figée à 1e-7 ;
- les deux scénarios renommaient leur solution vers le même dossier `0.0001`
  au premier adjoint (`post/rename_guard.py`).

Données : jony3, `/home/jony/dafoamRuns/codex_pilot_20261205T102947Z/cases/pilot_{totals,fdA,fdB}/derivative.json`.

### Diagnostic de l'adjoint (6 décembre 2026)

| calcul | dCL/dmain10 à 10° | dCL/dα à 10° | dCL(9°)/dmain10 |
|---|---|---|---|
| DF | 0,9288 | 0,00826 | 0,736 (3 mm) / 0,653 (1,5 mm) |
| pilote : 2 scénarios, GMRES 1e-6 | 0,8810 | 0,01034 | 0,9305 |
| D1 : sans sonde | 0,8810 | 0,01034 | — |
| D2 : GMRES 1e-10 | 0,8810 | 0,01034 | 0,9305 |
| D3 : cas principal seul à 9° | — | — | 0,9279 |

- Pas de mélange entre scénarios : D1 et D3 reproduisent le pilote à 1e-4 près.
- Pas de défaut de résolution de l'adjoint : D2, avec environ 650 itérations
  GMRES, donne les mêmes chiffres à 1e-6 près.
- L'écart vient donc de la cohérence entre le calcul direct et sa
  linéarisation, ou de la réponse elle-même, qui n'est pas lisse à l'échelle
  de 1e-4.
  - Sur le CL à 9°, les DF à 3 et 1,5 mm s'écartent de 12 %. Les accroissements
    successifs (0,80 ; 0,61 ; 0,70 ; 0,83 /m) ne sont pas monotones.
  - Le CL à 10° diffère de 7e-5 entre départ à froid et départ à chaud,
    alors que les deux calculs sont arrêtés à 1e-8.
  - Le résidu OpenFOAM normalisé (critère de `primalMinResTol`) ne mesure
    peut-être pas le résidu complet que linéarise l'adjoint.
- Pistes suivantes :
  - imprimer le résidu complet de DAFoam (`calcPrimalResidualStatistics`) à
    l'état convergé ;
  - refaire les DF avec un résidu de 1e-10 ;
  - tester un schéma de convection sans limiteur à la place de
    `bounded Gauss linearUpwindV`.

### Diagnostic de cohérence (6 décembre 2026)

Trois calculs sur jony3 (8 rangs, Mantle +1, sans sonde, GMRES 1e-8,
`launch_pilot_c.sh`) :

- C2a : 10° ;
- C2b : 9° ;
- C3 : 10°, schéma `bounded Gauss linearUpwind grad(U)` sans limiteur V.

C2a et C2b sont arrêtés à un résidu de 1e-10, C3 à 1e-8.

**Résidu complet de DAFoam.** À 1e-10, la norme 2 du résidu de U vaut
(0,036 ; 0,025), contre (3,65 ; 2,37) à 1e-8 et (37,3 ; 23,8) à 1e-7. Elle
baisse d'un facteur 10 par décade, sans plancher : l'état direct est bien une
racine du résidu que linéarise l'adjoint.

**Bruit.** Entre la base et la base répétée, le CL diffère de 1e-6 à 1e-10,
contre 7e-5 à 1e-8. L'incertitude de répétition u_D devient négligeable
(moins de 0,1 %).

**Différences finies et adjoint au résidu 1e-10.** DF centrées ; les
pentes sont en /m pour le point 10 et en /° pour l'angle.

| α | grandeur | variable | adjoint | DF h | DF h/2 | écart (h/2) | verdict |
|---|---|---|---|---|---|---|---|
| 10° | CL | point 10 | 0,8869 | 0,9396 | 0,9335 | 5,0 % | échec / limite |
| 10° | CL | angle (±0,2°) | 0,01042 | 0,00845 | — | 23 % | échec |
| 10° | séparation principal | point 10 | −0,754 | −0,769 | −0,761 | 0,9 % | vérifié |
| 10° | séparation principal | angle | 0,0284 | 0,0286 | — | 0,8 % | vérifié |
| 10° | séparation volet | point 10 | 0,0292 | 0,0304 | 0,0294 | 0,6 % | vérifié |
| 9° | CL | point 10 | 0,9379 | 0,7353 | 0,6523 | 44 % | échec |
| 9° | CL | angle | 0,01700 | 0,01623 | — | 4,8 % | vérifié |
| 9° | séparation principal | angle | 0,00410 | 0,00424 | — | 3,3 % | vérifié |
| 9° | séparation volet | point 10 | 0,561 | 0,553 | 0,548 | 2,3 % | vérifié |
| 9° | séparation volet | angle | −0,00869 | −0,00894 | — | 2,8 % | vérifié |

La séparation du volet en angle à 10° (écart de 34 %) n'a pas de signal :
elle passe par un minimum à la base (0,00232 ; 0,00233 ; 0,00239).

- **La convergence n'était pas la cause.** Les DF à 1e-10 reproduisent celles
  à 1e-8 à 1e-3 près (CL à 9° : 0,736 et 0,653 à 1e-8 ; 0,735 et 0,652 à
  1e-10), et l'adjoint ne bouge pas (0,8810 contre 0,8869 au point 10 à 10°).
- **La non-linéarité du CL est réelle.** À 9°, les accroissements successifs
  du CL en fonction du point 10 (0,80 ; 0,61 ; 0,70 ; 0,84 /m par pas de
  1,5 mm) restent non monotones avec un bruit de 1e-6. La réponse change de
  courbure à l'échelle du millimètre, en même temps que la séparation du
  volet varie fortement (0,0040 à 0,0073).
- **L'adjoint du CL sort de l'encadrement des sécantes.**
  - À 10° en angle, les pentes à gauche et à droite valent 0,00964 et
    0,00726 /°. L'adjoint, 0,0104, est hors de cet intervalle.
  - À 9° au point 10, il vaut 0,94 alors que les sécantes vont de 0,61 à
    0,84.
  - Pour une réponse lisse, la dérivée locale se trouve entre ces deux
    pentes.
- **Accords partiels des séparations.** Les labels doivent suivre la
  reclassification du 8 décembre ; ces contrôles ne prouvent pas à eux seuls
  l'ensemble du jacobien et de ses produits.
- **Ce qui reste.** L'erreur porte soit sur les dérivées partielles propres
  au CL (`force`, `normalToFlow`, dF/dW ou dF/dX), soit sur une réponse non
  lisse à une échelle plus petite que 1,5 mm (commutations du limiteur
  `linearUpwindV` ou des bornes `bounded`).
- **C3 ne conclut pas.** Sans limiteur V, le calcul direct stagne à un
  résidu de 1,4e-3 jusqu'au plafond de 24 000 itérations (« Primal solution
  failed »). Le schéma `linearUpwindV` reste nécessaire sur ce maillage.

### Raffinement du pas (6–7 décembre 2026)

Deux calculs C4 à 10° et 9° (`launch_pilot_c4.sh`), au même résidu de 1e-10 et
avec la même base que C2 (CL identique à 1e-7, base répétée à 1,6e-6 près) :

- point 10 à ±0,75 et ±0,375 mm, angle à ±0,1 et ±0,05° ;
- adjoint du CD en plus (`DERIVATIVE_EXTRA_OF`).

Pentes de DF centrées en fonction du pas, comparées à l'adjoint ; les pentes
sont en /m pour le point 10 et en /° pour l'angle.

| α | grandeur | variable | adjoint | pas : 3 / 1,5 / 0,75 / 0,375 mm, ou 0,2 / 0,1 / 0,05° |
|---|---|---|---|---|
| 10° | CL | point 10 | 0,887 | 0,940 / 0,934 / 0,838 / 0,767 |
| 10° | CL | angle | 0,0104 | 0,0084 / 0,0095 / 0,0096 |
| 10° | CD | point 10 | −0,129 | −0,131 / −0,132 / −0,127 / −0,123 |
| 10° | CD | angle | 0,00999 | 0,01002 / 0,00992 / 0,00995 |
| 9° | CL | point 10 | 0,938 | 0,735 / 0,652 / 0,636 / 0,661 |
| 9° | CL | angle | 0,0170 | 0,0162 / 0,0132 / 0,0137 |
| 9° | CD | point 10 | −0,112 | −0,107 / −0,103 / −0,102 / −0,103 |
| 9° | CD | angle | 0,00792 | 0,00794 / 0,00806 / 0,00805 |

- **Les DF du CL ne convergent pas quand le pas diminue : elles errent.**
  - À 10°, les sécantes successives du CL en fonction du point 10 valent
    1,10 ; 1,07 ; 1,01 ; 0,79 ; 0,74 ; 0,81 ; 0,99 ; 0,79 /m.
  - En angle, elles valent 0,0085 ; 0,0097 ; 0,0118 ; 0,0074 ; 0,0092 ;
    0,0062 /°.
  - Ces ondulations du CL, d'environ 1e-4, sont 100 fois plus grandes que la
    reproductibilité (1e-6). La réponse discrète du CL est réellement non
    lisse sous le millimètre et sous 0,1°.
- **Contrôle partiel par la traînée, sans preuve générale des partielles CL.**
  - Le CD utilise le même code `force`, mais le mode `parallelToFlow`, contre
    `normalToFlow` pour CL. Les écarts en angle sont faibles aux deux
    incidences (0,3 à 1,8 %), sans suffire au test complet de Taylor.
  - Au point 10, le CD est vérifié à 10° ; à 9°, l'écart est de 5 à 10 %.
  - Les séparations sont vérifiées, sauf la séparation du principal au point
    10 à 9° pour les petits pas (6 à 10 %).
- **Hypothèse.** L'adjoint pourrait donner une pente de branche locale et les
  DF une tendance moyenne. La présence de sauts et cette interprétation de
  l'adjoint ne sont pas démontrées par les seules sécantes disponibles.
  - À 10°, l'adjoint du CL tombe dans la dispersion des DF (5 à 15 %).
  - À 9°, il dépasse toutes les sécantes (0,94 contre 0,50 à 0,84 /m), ce qui
    est cohérent avec des branches de pente ≈ 0,94 séparées par des sauts
    négatifs.
  - La marge CL(α) − CL(α−1), d'environ 0,01, est une différence de deux CL
    ondulants. Son gradient n'est pas exploitable par l'optimiseur.
  - Les séparations et le CD sont nettement plus lisses.
- Origine probable des ondulations (non testée) : commutations discrètes du
  limiteur `linearUpwindV` et des termes `bounded`, la loi de paroi itérative
  `nutUSpaldingWallFunction`, ou les commutations entrée/sortie
  `inletOutlet` en champ lointain.

### Origine des ondulations du CL, premier tour (7 décembre 2026)

Même balayage que le cas de référence C2 + C4 : point 10 de 0 à ±3 mm,
angle de 0 à ±0,2°, 10°, résidu 1e-10, calcul direct seul
(`launch_pilot_r.sh`, `pilot_point_sweep.json`). La mesure est l'écart
quadratique moyen du CL autour d'un ajustement cubique
(`pilot_roughness.py`). Sur le cas de référence, il vaut 3,8e-5 pour le
point 10 et 3,2e-5 pour l'angle. Les séparations sont lisses : leurs sécantes
sont monotones.

| Variante | Résultat |
|---|---|
| R1 : `nutUSpaldingWallFunction` à une tolérance de 1e-10 et 100 itérations au maximum (au lieu de 0,01 et 10) | Tous les CL identiques à la référence à 1e-6 près, ondulations comprises. **La loi de paroi est exclue.** |
| R2 : `bounded Gauss vanAlbadaV`, limiteur lisse | Le calcul direct stagne à un résidu de 1,1e-5 (CL 3,132), avec échec au plafond de 24 000 itérations. |
| R3 : U et nuTilda imposés en champ lointain, p restée imposée | Diverge dès les premières centaines d'itérations : p et U imposés tous les deux surcontraignent le problème. Erreur de montage. |
| R4 : R1 + R2 + R3 | Diverge comme R3. |

- **Les ondulations sont déterministes.** Deux calculs indépendants donnent
  les mêmes CL point par point à 1e-6 près. Ce n'est pas du bruit de
  convergence : c'est la réponse discrète du schéma.
- **Second tour** (`launch_pilot_r2.sh`) :
  - R5 : convection de U au premier ordre (`bounded Gauss upwind`). Il ne
    reste plus de limiteur, seulement les changements de sens du décentrement.
  - R6 : U et nuTilda imposés en champ lointain, p à gradient nul
    (`fixedGradient 0`, car DAFoam refuse `zeroGradient` sur ce patch) et
    point de référence de pression en cellule 0.
  - Ce sont deux diagnostics, pas des réglages de production.

### Origine des ondulations du CL, second tour (7 décembre 2026)

- **R5 : convection de U au premier ordre (`bounded Gauss upwind`).** Le
  calcul converge à 1e-10 sur les 16 points du balayage, et le CL devient
  lisse.

  | Balayage | écart RMS du CL autour de l'ajustement cubique, référence | R5 |
  |---|---|---|
  | point 10 | 3,8e-5 | 3,0e-7 |
  | angle | 3,2e-5 | 6,3e-7 |

  - Les sécantes du point 10 sont monotones : 1,383 ; 1,349 ; … ; 1,253 /m.
  - La base répétée est reproduite à 6e-7 près.
  - Les bascules `inletOutlet` du champ lointain sont toujours présentes
    dans R5, mais leur activation peut changer avec l'écoulement. R1 exclut
    la tolérance itérative testée, pas tout effet de la loi de paroi.
    **Le limiteur est suspecté ; R5 ne l'isole pas causalement**, car le
    schéma et l'écoulement changent simultanément.
  - R5 n'est pas une configuration utilisable : il prédit un CL de 3,026 à
    10° et un CL qui décroît déjà avec l'angle (dCL/dα ≈ −0,012 /°), ce
    qui est le décrochage prématuré typique d'un schéma du premier ordre.
- **R6 : champ lointain U fixé et `fixedGradient 0` sur p.** Le résidu de p
  reste à 1 et le CL vaut 69 jusqu'au plafond. Ce montage est encore
  inconsistant ; il n'est plus nécessaire après R5.
- **Rappel des essais sur le schéma :**
  - `linearUpwind` sans limiteur stagne à 1,4e-3 (C3) ;
  - `vanAlbadaV` stagne à 1,1e-5 (R2).
  - Un schéma du second ordre lisse et convergent reste à trouver. Les pistes
    sont un limiteur dérivable sur le gradient (`cellLimited<Venkatakrishnan>`
    ou `cellLimited<cubic>`) avec `linearUpwind`, ou `LUST`.

### Schémas lisses (S1–S3) et validation NLR7301 (7–8 décembre 2026)

**Balayages S sur le cas codex** (10°, résidu 1e-10, `launch_pilot_s.sh`). Les trois
convergent sur les 16 points.

| Schéma | CL à 10° | pente du CL au point 10 | dCL/dα | écart au cubique, point 10 |
|---|---|---|---|---|
| `linearUpwindV` (référence) | 3,147 | +0,9 /m | 0,009 /° | 3,8e-5, sécantes en zigzag |
| S1 : `linearUpwind` avec `cellLimited<Venkatakrishnan>` | 3,208 | +0,3 /m | 0,013 /° | 6,7e-5, zigzag |
| S2 : `linearUpwind` avec `cellLimited<cubic>` 1,5 | 3,198 | −0,2 /m | 0,031 /° | 2,6e-5, zigzag |
| S3 : `LUST` | 3,100 | −0,4 à −1,15 /m | 0,045 /° | 7,2e-5 |

Pour S3, le résidu cubique est dominé par une forte courbure : ses sécantes,
de −0,37 à −1,15 /m, sont presque monotones.

- Les limiteurs de gradient ne lissent pas le CL.
- `LUST` est localement plus régulier, mais il décrit un tout autre
  écoulement : CL plus bas, pente en α cinq fois plus forte.
- **Le signe de la sensibilité au point 10 dépend du schéma** sur Mantle +1.

**Validation NLR7301** (`nlr7301/`, données copiées du projet multifoil avec
leurs empreintes).

- Montage : Mantle +1 (68 254 cellules), même famille de maillage que le cas
  codex ; `simpleFoam` natif incompressible, SA standard, Re 2,51e6, départ à
  froid ; seul le schéma de convection de U change.
- L'essai est à Mach 0,185 : la colonne « essai, incompressible » le
  ramène par Prandtl–Glauert (× 0,983).

| α | essai | essai, incompressible | `linearUpwindV` | `LUST` | cubique |
|---|---|---|---|---|---|
| 6 | 2,423 | 2,381 | 2,370 | 2,335 | 2,372 |
| 10 | 2,874 | 2,824 | 2,793 | 2,773 | 2,794 |
| 12 | 3,059 | 3,006 | 2,959 | 2,952 | 2,915 |
| 13,1 | 3,147 | 3,093 | **3,027** | décroché (≈1,94 ± 0,30) | décroché (≈1,94 ± 0,60) |
| 14,1 | 3,192 (CL max mesuré) | 3,137 | décroché | décroché | décroché |
| 15,1 | décroché (2,03) | — | décroché | décroché | décroché |

- **Pente dCL/dα (/°).**

  | Intervalle | essai | `linearUpwindV` | `LUST` | cubique |
  |---|---|---|---|---|
  | 6–10° | 0,113 | 0,106 | 0,110 | 0,106 |
  | 10–12° | 0,093 | 0,083 | 0,090 | 0,060 |
  | 12–13,1° | 0,080 | 0,062 | décroché | décroché |

- **Cp mesurés, écart moyen |ΔCp|.**
  - À 6°, les trois schémas sont proches : 0,036 à 0,045 sur le principal et
    0,027 à 0,032 sur le volet.
  - À 13,1°, seul `linearUpwindV` est attaché : écart de 0,072 sur le
    principal et 0,027 sur le volet. Il prédit un pic de −Cp de 11,5, pour
    12,3 mesuré.
  - `LUST` et le cubique ont décroché : écart d'environ 1 sur le principal.
- **Lecture.**
  - Loin du décrochage, les schémas sont équivalents (à 1 à 2 % près).
  - Près du CL maximal, **`linearUpwindV` est le seul fidèle à l'essai** :
    il reste attaché à 13,1°, avec une pente et des Cp corrects. `LUST` et
    le limiteur cubique décrochent environ 1° trop tôt par rapport à
    `linearUpwindV`, et 2° trop tôt par rapport à l'essai.
  - Sur Mantle +1, tous les schémas décrochent avant le CL maximal mesuré
    (14,1°).
  - Ce résultat soutient une préférence provisoire de schéma pour les
    diagnostics ; il ne départage pas les signes de sensibilité sur codex.
    Aucun essai ne mesure la perturbation du point 10 et les modèles diffèrent.
- **En cours.** Mantle +2 (190 235 cellules), `linearUpwindV` et `LUST` à
  6, 10, 13,1 et 14,1°.
- La première extraction des Cp avait échoué (p non chargé, il manquait
  `-fields '(p)'`). Elle a été refaite par `post_cp.sh` sur les champs
  convergés.

## Interprétation

Ces points sont des explications, pas des mesures.

- Avec une pression fixée sur une frontière proche, le domaine d'origine se
  comporte comme une veine confinée. Ce confinement réduit la portance en
  régime attaché et stabilise artificiellement l'écoulement près du maximum.
  C'est cohérent avec les deux effets mesurés : CL plus bas à 8°, décrochage
  plus tardif.
- La référence à 14,82° résulte probablement de deux artefacts qui
  s'additionnent : le confinement du domaine et la dissipation du maillage
  snappy de base, notamment la première cellule épaisse sur le volet.
- L'écart persistant entre mailleurs à +1 vient sans doute de la topologie
  proche paroi : couches snappy minces ou effondrées contre couches Mantle
  continues. La finesse seule ne l'explique pas. Il n'a pas pu être tranché,
  faute de niveau +2 utilisable.

## Ce qui reste ouvert

- Lever l'écart entre mailleurs. Pistes possibles :
  - un calcul pseudo-instationnaire à +2 (rhoPimpleFoam, qui fonctionnait à
    +1), environ 5 à 8 h par cas ;
  - un diagnostic du couplage compressible à +2 (simpleFoam incompressible,
    SIMPLEC).
- Revoir l'attribution des divergences de Mantle +1 à 14,82°, à la lumière du
  diagnostic +2.
- Relancer `checkMesh` sur les maillages Mantle en anneau construits avant le
  correctif `0/meshPhi`, du 4 décembre.
- Choix du mailleur de référence : décision de l'utilisateur. snappy reste la
  référence active.

## Reproduire

Le `README.md` décrit le plan initial et les commandes de lancement. Les
scripts `quick_*.sh` et `launch_*.sh` sont les compléments lancés ensuite,
chacun documenté en tête de fichier :

- Mantle : `run_mantle_plan.sh`, `quick_mantle.sh`, `quick_mp1.sh` ;
- polaires : `quick_polar.sh` avec les fichiers `list_*.txt` ;
- instationnaire Mantle : `quick_munsteady.sh` ;
- y+ : `quick_yplus.sh`, `plot_yplus.py` ;
- captures : `render_extrados.py`, `compose_shots.py` ;
- essais +2 : `quick_p2*.sh`, `quick_sfix.sh`, `quick_mfix.sh`,
  `quick_sdiag*.sh`.

Données sur jony3 : `/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z/`
(`results.csv`, `results.json`, `cases/*/result.json`, `diag/`). Le dossier
local `results/` n'est pas versionné.

Dépendance : les scripts Mantle importent `studies/mesh_study/`, pas encore
versionné.
