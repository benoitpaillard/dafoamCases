# Audit pariétal du 8 décembre 2026 — S02

## Mise à jour après la capture incompressible et la fin NLR +2

La capture codex à 10° a convergé au temps 8102 : CL=3,147266020226,
résidu minimal 9,99098e-11 pour la cible 1e-10. Le dernier échantillon de
continuité imprimé est 2,34946e-13 (somme locale, avant l'arrêt final).
Le primal a pris environ 3 281 s. Aucun adjoint n'a été calculé. Le départ
était uniforme ; le libellé interne `primal_mode=strict` décrit ici le mode
d'arrêt et ne transforme pas ce départ en reprise de champs convergés.

Le conteneur a initialement terminé avec code 1 lors du **contrôle
d'équivalence**, après la réussite du primal et des extractions. Cause
identifiée : l'audit utilisait rho=1,22523, alors que le résultat DAFoam
enregistre rho=1,2252256827617731 et tauRef_solver=0,8161761658031087.
Cette approximation change le signal principal de 2,551e-8, juste au-delà
de la tolérance fixée avant le calcul (1,856e-8).

Correction : l'extracteur version 2 reprend la densité exacte enregistrée
lorsqu'elle existe ; le comparateur refuse désormais une échelle en unités
solveur différente. La référence arrondie reste explicitement étiquetée
pour les cas natifs dépourvus de cette métadonnée. **Aucune tolérance
relâchée, aucune nouvelle résolution CFD pour ce correctif.**

| Élément | DAFoam à 10° | Extraction corrigée | Erreur absolue |
|---|---:|---:|---:|
| Principal | 0,01855973705766487 | 0,01855973705769382 | 2,90e-14 |
| Volet | 0,00231846516619831 | 0,00231846516631638 | 1,18e-13 |

Les champs/scalaires sont donc cohérents sur cet état incompressible, en
plus de l'état compressible décrit plus bas. La qualification des dérivées
et les plafonds physiques restent distincts et non acquis.

Preuves locales : `results/stall_20261208/capture_frozen/` (580 fichiers,
29 685 289 octets vérifiés), `capture_transfer_manifest.json`,
`capture_corrected/comparison.json`. Analyse corrigée également exécutée
sur jony3 dans `codex_stall_audit_20261208/s02_followup/capture_validation.json`.
L'échec d'origine reste conservé ; le conteneur n'a pas été relancé.

### Contrôle NLR7301 de maillage disponible

SA natif incompressible, schéma linearUpwindV ; CL est la moyenne source
et S l'instantané du dernier champ, avec la même référence de 1 Pa/rho
adopté sur les deux maillages.

| α | CL +1 | CL +2 | S principal +1 | S principal +2 | S volet +2 |
|---:|---:|---:|---:|---:|---:|
| 6° | 2,36977904 | 2,34547743 | 0,00255412 | 0,00183421 | 0,00066629 |
| 10° | 2,79349589 | 2,78751797 | 0,00316237 | 0,00186652 | 0,00074893 |
| 13,1° | 3,02732618 | 3,05244800 | 0,00641070 | 0,00193561 | 0,00044328 |

Les trois +2 portent le label source
`converged` à respectivement 6 000, 8 000 et 10 000 itérations. Leur code
de sortie 1 provient d'une erreur du post-traitement Cp (recherche du nom
de fichier), pas de l'absence des champs finaux : les `main.raw`/`flap.raw`
et les champs reconstruits sont présents. Ce label CL ne qualifie pas
l'adjoint ni l'ensemble des résidus.

À 13,1°, le +2 relève CL d'environ 0,0251 et réduit S principal d'environ
70 %. Cette sensibilité exclut une calibration universelle fondée sur le
seul +1. Le contrôle de décalage du décrochage reste incomplet : le point
14,1°/+2 a été arrêté **sur demande de ressources**, à 1790, sans label
physique. L'audit version 2 lui donne explicitement `stopped_by_user`.

Correction opérationnelle : tuer le superviseur du cas arrêté a fait
terminer la file `xargs` après les deux cas encore actifs. Les quatre cas
+2/LUST n'ont pas été lancés, contrairement à ce que laissait prévoir le
premier compte rendu de réduction à deux slots. Aucun n'est relancé ici.
Les scripts conservent la limite 2×8 pour une continuation ultérieure et
le marqueur d'arrêt protège le point 14,1°/linearUpwindV.

### Étape suivante bornée

Une seule capture supplémentaire à **10,5°**, même CAD/FFD/maillage et
départ uniforme, sert à tester le point de garde +0,5° proposé depuis 10°.
Un slot MPI de 8 rangs, 16 GiB, cap 24 000 / résidu 1e-10 / timeout 4 h.
Ce calcul mesure convergence et séparation ; il n'implémente pas encore
le scénario multipoint ni un plafond de non-décrochage. Aucun autre cas
NLR, aucun adjoint et aucune optimisation ne sont lancés dans cette étape.

19 tests diagnostiques passent, dont régression sur la densité arrondie,
vérification de l'échelle solveur, incidence attendue et exclusion d'un
arrêt utilisateur. Manifeste historique et syntaxe des scripts vérifiés.

## Résultat et décision

L'extraction hors ligne fonctionne sur les 27 états disposant d'un champ
`wallShearStress`. Une comparaison supplémentaire, sans résolution CFD,
retrouve les deux scalaires DAFoam d'un état compressible sauvegardé à
environ 1e-11 près. **Conserver le capteur C++ actuel.** L'effet de projection
au bord d'attaque est mesurable, mais ces résultats ne démontrent pas qu'il
empêche une calibration utile de la contrainte.

**Les plafonds principal/volet restent indéterminés.** Il manque les champs
de la polaire codex incompressible, des géométries indépendantes et une
qualification des états proches des limites. Le diagnostic ne certifie
aucun gradient et ne lève pas le blocage de l'objectif CL.

La capture incompressible à 10° et son analyse corrigée sont achevées,
comme décrit dans la mise à jour ci-dessus. Les observations suivantes
conservent la provenance et le périmètre de l'audit initial.

## Acquisition et couverture

Audit jony3 : `/home/jony/dafoamRuns/codex_stall_audit_20261208/audit/`.
Unité `codex-stall-fields-20261208T090717Z`, code de sortie 0,
état `completed_with_diagnostics`, 15,21 s de travail.
Script SHA-256 : `a6d067f8bcc0978e72e98232b58dfba809dae6fb4f76c1cda8fcac59a6ba9ccc`.

| Statut | Cas |
|---|---:|
| Instantané extrait, usage diagnostique | 27 |
| Aucun champ pariétal de solution sauvegardé | 106 |
| Actif ou inachevé, exclu | 3 |
| Incidence manquante, exclu | 2 |
| Erreur ou format non résolu | 0 |
| Total inventorié | 138 |

Les 27 états comprennent 18 NLR7301/+1 (six incidences, trois schémas)
et neuf états codex natifs compressibles, dont deux instationnaires. Les
temps des champs correspondent aux `last_time` de leurs résultats.
Les pilotes C2/C4 n'ont conservé aucun champ de solution exploitable : leurs
répertoires `processor*` ont été supprimés par le pilote historique.
Les trois cas NLR7301/+2 étaient exclus au moment de cette acquisition.
Ne pas transformer ces absences en observations attachées ou décrochées.

Copie locale : `results/stall_20261208/fields/`, 193 fichiers / 8 535 030 octets,
vérifiés par SHA-256 contre jony3. Manifeste de transfert :
`results/stall_20261208/fields_transfer_manifest.json`. Chaque résultat
contient aussi les empreintes des champs, du maillage et des métadonnées lus.

## Vérification de l'extraction

État `yp_mantle_a13`, temps 6762, α=13°, compressible DARhoSimpleFoam,
Mantle historique, scalaire `logs/primary_state.json`. Une copie isolée de
ses champs a reçu uniquement `rhoSimpleFoam -postProcess -func wallShearStress`.
Cette commande n'exécute pas de résolution des équations. Les dictionnaires
étaient déjà adaptés à SA natif par l'ancien post-traitement yPlus ; aucune
modification des fichiers copiés préexistants ni des sources n'a été constatée.

| Élément | DAFoam sauvegardé | Extraction | Erreur absolue |
|---|---:|---:|---:|
| Principal | 0,006119270644465 | 0,006119270641539 | 2,93e-12 |
| Volet | 0,003075156281013 | 0,003075156291035 | 1,00e-11 |

Le test de comparaison utilise `max(1e-8, 1e-6*abs(S_DAFoam))`, avec
contrôle des paramètres du capteur, de l'incidence et du scénario. Ce
résultat établit l'équivalence numérique de la reconstruction sur cet état,
y compris le signe du cisaillement, le masque et la pondération surfacique.
Il ne démontre ni l'égalité générale SA/SA-Fv3 ni la justesse de l'adjoint.
La conversion incompressible est testée unitairement ; la capture suivante
vérifie sa chaîne complète sur des champs réels.

Outils : `postprocess_stall_snapshot.py`, `audit_stall_fields.py`,
`summarize_stall_fields.py`. Preuves supplémentaires sur jony3 :
`equivalence_native/yp_mantle_a13/{source_manifest,postprocess_result}.json`,
`equivalence_native_audit/`. Aucune image reconstruite.

## Effet de la projection et possibilité de calibration

Le capteur courant est recalculé avec beta=10, tauRef=1 Pa, masque
d'extrados de pente 20 et rho=1,22523 kg/m³ pour les champs cinématiques.
La tangente comparée est `(-ny_fluid,nx_fluid,0)`, orientée vers le bord de
fuite sur l'extrados, avec le même masque lisse. C'est un diagnostic, pas
une nouvelle définition validée pour toutes les géométries.

Sur NLR7301/+1/linearUpwindV :

| α | S principal actuel | S tangentiel | Écart des projections dans les premiers 5 % de l'étendue x | Label source |
|---:|---:|---:|---:|---|
| 6° | 0,00255412 | 4,09e-9 | 0,00255412 | converged |
| 10° | 0,00316237 | 1,44e-8 | 0,00316233 | converged |
| 12° | 0,00278906 | 0,00002566 | 0,00273567 | converged |
| 13,1° | 0,00641070 | 0,00219109 | 0,00330909 | converged |
| 14,1° | 0,46704981 | 0,46417473 | 0,00256096 | not_converged |
| 15,1° | 0,40115005 | 0,39796113 | 0,00283963 | not_converged |

La zone est définie par l'étendue des coordonnées x des faces du patch,
sans prétendre être une abscisse curviligne. À 10°, presque tout l'écart
entre projections vient de cette zone du bord d'attaque. La présence d'un
signal de fond non monotone avec α doit être intégrée à la calibration.
Aux fortes incidences, les deux projections montrent une séparation étendue.

L'écart entre 0,0064 et 0,467 ne sélectionne aucun plafond particulier :
une large plage de seuils séparerait ces deux instantanés. Il ne justifie
pas automatiquement 0,05 ou 0,06. Les labels sont ceux des résumés sources,
fondés sur leur protocole de convergence ; ils ne constituent pas une
qualification résiduelle/continuité/adjoint. Les états oscillants restent
des instantanés, jamais une moyenne du capteur.

Le volet peut rester presque entièrement attaché alors que le principal
se sépare fortement (par exemple LUST à 13,1°). Les deux observables doivent
donc rester distinctes. L'absence de label physique indépendant pour chaque
champ interdit de publier ici un taux de faux négatifs ou de faux positifs.
La référence expérimentale NLR7301 et le contrôle +2 restent nécessaires ;
le biais de décrochage précoce du +1 ne se corrige pas en relevant un seuil.

![Capteurs NLR7301 et CL](figures/stall_nlr_sensors_20261208.png)

## Reproduction et suite

```bash
python3 studies/cfd_validity/summarize_stall_fields.py \
  --audit studies/cfd_validity/results/stall_20261208/fields \
  --equivalence studies/cfd_validity/results/stall_20261208/equivalence_native_audit \
  --output studies/cfd_validity/results/stall_20261208/field_summary
python3 post/test_stall_diagnostics.py
```

16 tests passent, dont trois nouveaux contrôles d'équivalence (échelle,
paramètres, état ambigu, scénario incorrect, valeurs non finies), et rejet d’un arrêt au cap sans preuve résiduelle. Syntaxe
Python et shell de la capture vérifiée. Le manifeste historique de 2 334
fichiers vérifie à nouveau. Les erreurs connues des fixtures FFD du contrôle
global n'ont pas été réparées ; le contrôle global n'a pas été relancé.

Après la capture : vérifier son arrêt et la comparaison, compléter la
couverture de calibration par l'expérience minimale informative, puis
implémenter et tester `stall_guard` selon S04. Aucun capteur ne doit être
promu sur la seule base de ce rapport. Lancer S05 seulement après ces gates.

## Tableau intégral des instantanés de l'audit initial

Les valeurs sont sans dimension. Le tableau n'inclut pas la capture
incompressible à venir, ni la comparaison compressible supplémentaire.

| Cas | α | Label source | S principal | S tangentiel principal | S volet |
|---|---:|---|---:|---:|---:|
| m_nat_d100_io | 14.8229 | not_converged | 0.61180883 | 0.61012114 | 0.00000890 |
| m_nat_orig_fs | 14.8229 | converged | 0.23052462 | 0.23005969 | 0.00003315 |
| m_nat_orig_io | 14.8229 | converged | 0.12579125 | 0.12619939 | 0.00004172 |
| m_uns_d100_o0 | 14.8229 | statistics | 0.62231025 | 0.62123556 | 0.00001456 |
| nat_d100_io | 14.8229 | not_converged | 0.61231741 | 0.60971819 | 0.00000496 |
| nat_d100_p1_io | 14.8229 | not_converged | 0.38533978 | 0.38239406 | 0.00018239 |
| nat_orig_fs | 14.8229 | converged | 0.01644152 | 0.00812478 | 0.00097881 |
| nat_orig_io | 14.8229 | converged | 0.00583139 | 0.00006794 | 0.01443334 |
| uns_d100_p1 | 14.8229 | statistics | 0.50834896 | 0.50563134 | 0.00018628 |
| nlr_nlr_m_d100_p1_a10_cubic | 10 | converged | 0.00316236 | 0.00000000 | 0.00001487 |
| nlr_nlr_m_d100_p1_a10_lust | 10 | converged | 0.00316318 | 0.00000001 | 0.00017126 |
| nlr_nlr_m_d100_p1_a10_luv | 10 | converged | 0.00316237 | 0.00000001 | 0.00002678 |
| nlr_nlr_m_d100_p1_a12_cubic | 12 | converged | 0.03796502 | 0.03515785 | 0.00000805 |
| nlr_nlr_m_d100_p1_a12_lust | 12 | converged | 0.00274818 | 0.00000273 | 0.00010232 |
| nlr_nlr_m_d100_p1_a12_luv | 12 | converged | 0.00278906 | 0.00002566 | 0.00001589 |
| nlr_nlr_m_d100_p1_a13.1_cubic | 13.1 | not_converged | 0.90767721 | 0.90400922 | 0.00000462 |
| nlr_nlr_m_d100_p1_a13.1_lust | 13.1 | not_converged | 0.85190419 | 0.84792399 | 0.00002808 |
| nlr_nlr_m_d100_p1_a13.1_luv | 13.1 | converged | 0.00641070 | 0.00219109 | 0.00000999 |
| nlr_nlr_m_d100_p1_a14.1_cubic | 14.1 | not_converged | 0.43256569 | 0.43017474 | 0.15290553 |
| nlr_nlr_m_d100_p1_a14.1_lust | 14.1 | not_converged | 0.50020280 | 0.49739286 | 0.00001122 |
| nlr_nlr_m_d100_p1_a14.1_luv | 14.1 | not_converged | 0.46704981 | 0.46417473 | 0.11494672 |
| nlr_nlr_m_d100_p1_a15.1_cubic | 15.1 | not_converged | 0.40978490 | 0.40647528 | 0.00873102 |
| nlr_nlr_m_d100_p1_a15.1_lust | 15.1 | not_converged | 0.55324730 | 0.54972074 | 0.00000430 |
| nlr_nlr_m_d100_p1_a15.1_luv | 15.1 | not_converged | 0.40115005 | 0.39796113 | 0.19244083 |
| nlr_nlr_m_d100_p1_a6_cubic | 6 | converged | 0.00277121 | 0.00000001 | 0.00001977 |
| nlr_nlr_m_d100_p1_a6_lust | 6 | converged | 0.00260342 | 0.00000000 | 0.00017305 |
| nlr_nlr_m_d100_p1_a6_luv | 6 | converged | 0.00255412 | 0.00000000 | 0.00002873 |
