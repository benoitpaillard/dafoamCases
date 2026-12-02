# Validité physique de la CFD de `multiProfile_successiveTargets` — constat du 2 décembre 2026

## Conclusion

La CFD de `multiProfile_successiveTargets`, telle qu'elle est réglée, ne donne pas une traînée physiquement valide. La finesse et l'objectif minimisé par l'optimiseur (CD à CL imposé) ne sont donc pas exploitables. La portance n'est pas établie non plus : elle change quand on raffine le maillage.

Deux causes indépendantes, toutes deux mesurées :

1. **Domaine trop petit.** Les frontières sont à ±10 m pour 2 m de corde totale. Plus de la moitié de la traînée calculée est un artefact qui décroît comme l'inverse de la distance aux frontières.
2. **Maillage trop grossier.** Environ 9 600 cellules. La traînée restante est de la traînée de pression sur un écoulement attaché, ce qui n'est pas physique ; un maillage plus fin fait apparaître des décollements et le solveur stationnaire cesse de converger.

Conséquence pratique : ne pas classer les rapports de cordes ni les formes à partir des tableaux de `post/`, et ne pas relancer d'optimisation avant d'avoir corrigé le domaine et qualifié le maillage.

## Ce qui a été vérifié

### Cas étudié

- Géométrie : surface finale de `ratios032026/ratio1_BEST/iter5` (rapport de cordes 1, sortie IPOPT « Solved To Acceptable Level », CL 3,0998, CD 0,3264). Elle est identique, octet pour octet, à `ratios032026/ratio1_BEST/iter6/mep.stl`.
- Référence DAFoam : premier calcul de `iter6/logOpt6.txt` (« Primal Solver 001 »), incidence 0,0999999°, 9 638 cellules, CL 3,10774, CD 0,32621 après 1 000 itérations.
- Mise en données, relevée dans le cas :
  - 5 m/s, ν = 1,5·10⁻⁵ m²/s, corde totale 2 m, soit Re ≈ 6,7·10⁵ sur la corde totale et 3,3·10⁵ par élément ;
  - `DASimpleFoam`, Spalart–Allmaras, `nutUSpaldingWallFunction` ;
  - frontière `inout` : vitesse en `inletOutlet`, pression fixée à 0 sur toute la frontière ;
  - coefficients rapportés à 0,2 m² (corde totale 2 m × envergure 0,1 m) ;
  - maillage cfMesh `cartesian2DMesh`, `maxCellSize 1`, 25 mm sur les profils, 2,5 mm dans un rayon de 12 mm autour des bords d'attaque et de fuite, 5 couches.

### Recalculs

Même géométrie, même incidence, mêmes schémas et conditions aux limites, avec `simpleFoam` natif (OpenFOAM v2506) sur jony4. Seules différences avec le cas d'origine : `meshWaveFrozen` remplacé par `meshWave`, `residualControl` désactivé, vitesse d'entrée tournée de 0,1°.

| Cas | Frontières | Taille de maille | Cellules | Itérations | CL | CD | CL/CD | État |
|---|---|---|---:|---:|---:|---:|---:|---|
| `R10` | ±10 m | origine | 9 638 | 4 000 | 3,1085 | 0,3262 | 9,5 | convergé |
| `R30` | ±30 m | origine | 12 998 | 8 000 | 3,1940 | 0,1994 | 16,0 | convergé |
| `R100` | ±100 m | origine | 49 974 | 15 000 | 3,0821 | 0,1509 | 20,4 | convergé |
| `R100_fine` | ±100 m | ÷ 2 | 67 484 | 15 000 | 2,948–2,966 | 0,142–0,154 | ≈ 20 | oscille |
| `R100_xfine` | ±100 m | ÷ 4 | 129 038 | 20 000 | 1,71–2,76 | 0,11–0,68 | — | ne converge pas |

Les plages des deux dernières lignes sont les extrêmes sur les derniers 20 % des itérations.

- **La reproduction est fidèle.** `R10` retrouve le maillage d'origine (9 638 cellules) et ses coefficients (CL 3,1085 contre 3,1077 ; CD 0,3262 contre 0,3262). Les écarts mesurés ensuite viennent donc du domaine et du maillage, pas du changement de solveur.
- **Effet du domaine.** Entre `R10` et `R30`, puis entre `R30` et `R100`, CD suit CD∞ + k/R avec k ≈ 1,9 à 2,1 m et CD∞ ≈ 0,13. À ±10 m, l'artefact vaut donc environ 0,19 sur 0,33. `R100` n'est pas encore indépendant du domaine (il reste environ 0,02).
- **Répartition des efforts.** Le frottement ne vaut que 0,019 (`R10`) et 0,017 (`R100`) ; tout le reste est de la traînée de pression. L'élément principal porte une poussée (−0,104 dans `R10`, −0,240 dans `R100`) et l'élément arrière une traînée (+0,425, +0,386).
- **État de l'écoulement sur maillage d'origine.** Dans `R10` et `R100`, aucun frottement pariétal inversé entre 10 % et 90 % de corde, sur les deux faces des deux éléments. Une traînée de pression de 0,13 avec un écoulement attaché et un frottement de 0,017 est de la dissipation numérique.
- **Effet du raffinement.** Dans `R100_fine`, un décollement apparaît sur l'extrados de l'élément arrière à partir de 60 % de corde. Dans `R100_xfine`, l'extrados de l'élément principal décolle vers 60–90 % de corde sur l'instantané final et la portance de cet élément chute.
- **Signature dans toute la base.** Sur les 41 lignes de `post/best_by_ratio_and_CL_bin.csv`, CD/CL² vaut entre 0,0342 et 0,0402 (médiane 0,0350), quels que soient le rapport de cordes et la portance. Les écarts de finesse entre rapports à CL donné (par exemple 11,2 à 11,6 à CL 2,5) sont plus petits que l'artefact.

### Ce qui est correct dans le calcul d'origine

- La convergence itérative : résidus de vitesse vers 4·10⁻⁷, de pression vers 2·10⁻⁶, CL stable à 10⁻⁵ d'un calcul à l'autre. Tous les calculs s'arrêtent néanmoins au plafond de 1 000 itérations, parce que le résidu de `nuTilda` reste vers 1,4·10⁻⁴, au-dessus du seuil `primalMinResTol` de 10⁻⁴.
- Les y+ : moyenne 10 à 12, maximum 41, compatibles avec la loi de paroi de Spalding.

## Interprétation

Ces points sont des explications, pas des mesures.

- Avec une vitesse uniforme imposée en entrée et une pression fixée sur toute la frontière, le domaine se comporte comme une soufflerie à veine libre de hauteur H ≈ 21 m. Toute la portance doit sortir sous forme de quantité de mouvement déviée, ce qui coûte une traînée de l'ordre de c·CL²/(4H), soit 0,024·CL², environ 0,23 à CL 3,1. L'ordre de grandeur colle avec les 0,19 mesurés.
- À portance imposée, cet artefact est à peu près constant. L'optimiseur travaille donc sur le reste (≈ 0,13), qui est lui-même dominé par la dissipation numérique. Les formes « optimales » minimisent probablement une erreur numérique plutôt qu'une traînée.
- Dans les itérations de `ratio1_BEST`, l'incidence finit presque toujours sur sa borne basse (0°). Ce comportement est cohérent avec le point précédent mais je n'en ai pas cherché la cause.

## Limites de cette vérification

- Une seule géométrie, à incidence fixée et non à portance fixée.
- Les maillages frais diffèrent légèrement près des profils d'un domaine à l'autre : le CL varie de 3,08 à 3,19 entre `R10`, `R30` et `R100`. L'ajustement en 1/R néglige cet écart.
- `R100_fine` et `R100_xfine` échouent au contrôle d'allongement de `checkMesh` (246 cellules pour le premier). `R100_xfine` n'est pas une solution : il montre que le résultat grossier n'est pas convergé en maillage, pas ce que vaut l'écoulement réel.
- Aucun calcul instationnaire n'a été fait. On ne sait pas si un régime stationnaire attaché existe pour cette géométrie.
- Je n'ai pas testé d'autre condition de frontière (correction de tourbillon ponctuel, `freestream`).

## Portée sur les autres cas du dépôt

- **Même domaine, non testé.** `multiProfile`, `multiProfile_moga`, `rearNaca0009` et `incompressible_unsteady` appellent tous `surfaceGenerateBoundingBox mep.stl box.stl 10 10 10 10 0 0` dans leur `prePro.py`. Le même artefact y est attendu.
- **`codex`, non testé.** Son domaine va de −8 à 12 m en x et de −6 à 6 m en y pour 1 m de corde de référence, avec le même couple de conditions (`inletOutlet` en vitesse, pression fixée sur toute la frontière `inout`). L'estimation en veine libre donne une déviation d'environ 4° à CL 3,4. Comme `codex` maximise la portance, l'effet attendu porte sur l'incidence effective et la position du décrochage, donc sur le niveau de CL annoncé. C'est une estimation à vérifier par un essai de domaine avant de s'appuyer sur la référence CL = 3,3947.

## Reproduire

Les scripts sont à côté de ce fichier. Ils écrivent dans `/tmp/claude-cfdcheck` (chemin codé en dur) et lisent `~/dafoamCases/multiProfile_successiveTargets/ratios032026`, qui n'existe que sur jony4 (le motif `ratio*` est ignoré par git).

```bash
./mesh_case.sh R100 100 1        # nom, distance des frontières en m, facteur sur les tailles de maille
./run_case.sh R100 15000 16      # nom, itérations, processus MPI
python3 post_case.py /tmp/claude-cfdcheck/R100   # après « postProcess -func writeCellCentres -latestTime » dans le cas
```

- `results.csv` : coefficients finaux et plages des cinq cas.
- `wall_analysis_<cas>.txt` : répartition pression/frottement, part de frottement inversé et Cp par tranche de 10 % de corde.
- Les cas complets sont dans `/tmp/claude-cfdcheck` sur jony4 (235 Mo). Ce dossier disparaît au redémarrage de la machine.

Durées mesurées : 35 s pour `R10` (8 processus), 5 min pour `R30` (12), 22 min pour `R100` (16), 24 min pour `R100_fine` (24), 31 min pour `R100_xfine` (32).

## Suite recommandée

1. **Corriger le domaine.** Frontières à 100 cordes ou plus, avec un `maxCellSize` plus grand pour ne pas payer les cellules lointaines, puis refaire l'essai `R30`/`R100`/`R300` jusqu'à ce que CD ne bouge plus. Une condition de frontière corrigée du tourbillon serait l'alternative.
2. **Qualifier le maillage sur une géométrie fixe**, à portance imposée, avant toute optimisation : au moins trois niveaux, en surveillant l'apparition des décollements.
3. **Tester en instationnaire** la géométrie retenue, pour savoir si la solution stationnaire attachée du maillage grossier a un sens.
4. **Refaire l'essai de domaine sur `codex`** avant de reprendre sa qualification des gradients.
5. Ne réinterpréter les anciens tableaux qu'après ces étapes ; en l'état, ils ne permettent de conclure ni sur le rapport de cordes ni sur la finesse.
