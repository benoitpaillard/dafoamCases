# Audit des travaux DAFoam au 30 novembre 2026

Les travaux se répartissent entre les anciennes campagnes de profils 2D, le projet de portance maximale `codex`, et le projet hydrofoil 3D `wingOptim` avec son diagnostic `daFoamDebug`. La référence 2D du 5 octobre est conservée dans un bundle local vérifié. La reprise de l’optimisation reste bloquée par la vérification CFD des gradients réparés. Le projet 3D reste bloqué par la qualification du maillage et des tendances aérodynamiques.

L’inspection couvre le poste local, jony1, jony3 et jony4, avec accès SSH effectif aux trois serveurs. Les relevés et les scripts de collecte sont dans [`logs/analysis/workspace_audit_20261130`](../logs/analysis/workspace_audit_20261130/). Aucun calcul CFD, maillage, transfert d’image ou optimisation n’a été lancé. Les écritures concernent les preuves locales et cette documentation.

## Répartition des travaux et ressources actuelles

| Machine | Travaux DAFoam repérés | Disque disponible | RAM disponible |
| --- | --- | ---: | ---: |
| Poste local | Sources les plus récentes de `codex`, preuves et bundles ; copies compactes de `wingOptim` ; anciens cas 2D | 21,2 Gio | 6,6 Gio |
| jony1 | Aucun cas DAFoam retrouvé dans les emplacements inspectés ; bibliothèques pyGeo, pyOptSparse et autres outils CFD présents | 108,3 Gio | 57,5 Gio |
| jony3 | Ancien checkout `dafoamCases`, `wingOptim`, recherche maillage et `daFoamDebug` ; images DAFoam spécifiques présentes | 31,7 Gio | 92,4 Gio |
| jony4 | Archives volumineuses des profils 2D ; image du solveur `codex` ; ancien conteneur d’audit arrêté | 419,4 Gio | 26,1 Gio |

Les ressources sont des instantanés, calculés en Gio depuis les octets retournés par `df` et `free`. Jony3 reste le serveur de calcul imposé par `migration/hosts.json`. Ses 31,7 Gio disponibles sont légèrement sous le plancher de 32 Gio du lanceur. Les seuils mémoire historiques ne sont pas un blocage actuel sur jony3.

Aucun solveur DAFoam actif n’a été repéré. D’autres calculs existent : deux commandes MPI `interFoam` sur jony3 et une commande MPI `noveaThetaFilterFoam` sur jony4. Les serveurs ne sont donc pas entièrement inactifs.

## Conservation et divergence des copies

`/home/jony/dafoamRuns` est absent sur les trois serveurs. Le chemin du contrôle du 5 octobre, celui de la continuation c1 et celui de T08 ne sont donc plus disponibles à leurs emplacements documentés. Cela établit l’absence de ces chemins, sans établir la cause ni exclure une sauvegarde externe.

La copie locale contient le bundle `handoff_20261009`, qui conserve la référence du 5 octobre. Ce bundle est absent du checkout `~/dafoamCases/codex` sur jony3. Le bundle ancien `handoff` y reste présent et passe sa vérification complète de 2 334 fichiers.

Le checkout `codex` de jony3 est au commit `c3efe2b` du 18 septembre ; le poste local est au commit `723b5ce` du 7 octobre avec de nombreuses modifications ultérieures. Sur jony3, `post/geograd_sensitivity.py` et `post/dafoam_context.py` sont absents, et le driver ne contient pas la configuration réparée d’IDWarp. **Ne pas reprendre depuis ce checkout comme s’il contenait les réparations du 11 novembre.** Les snapshots de calcul historiquement déployés étaient distincts de ce checkout, mais leurs chemins sous `dafoamRuns` ont disparu.

Jony4 est au commit `0cdf1ce` du 18 mars avec des changements non commités, notamment dans `multiProfile_successiveTargets`. Il ne contient pas le sous-projet `codex`. Son conteneur `dafoam-two-element-baseline-audit` est arrêté depuis le 9 octobre, sortie 0, sans OOM ; son ancien montage pointe vers un chemin désormais absent. Ce conteneur n’est pas un checkpoint de calcul autonome.

Le cas Netgen 3D cité dans l’état de `wingOptim` n’occupe plus que 756 Kio sur jony3. Son dossier `checkpoints` est vide et le maillage de revue n’est plus présent aux chemins `review/case/constant/polyMesh/points[.gz]`. Les rapports subsistent ; la reprise à partir des checkpoints natifs annoncés dans les anciennes notes nécessite de retrouver les fichiers volumineux ou de reconstruire le cas.

## Profils 2D historiques

### multiProfile

Les scripts ne définissent pas tous le même problème : `runScript.py` maximise CL tandis que `runScript_anyElements.py` minimise CD à CL imposé. Il faut conserver le nom du driver avec chaque résultat.

Jony4 conserve 18 sorties `opt_IPOPT.txt` : 12 se terminent par une valeur invalide dans la fonction ou ses dérivées, 5 par la limite d’itérations, et 1 sans terminaison dans la fin de fichier collectée. Cet ensemble constitue un historique de développement, sans optimum certifié identifié par cet audit.

### multiProfile successiveTargets

Cette famille minimise la traînée à portance imposée, avec formes, déplacement et rotation du volet. Jony4 contient une version distincte du driver, modifiée le 8 juin : contrainte d’alignement de l’axe arrière avec une ancre dans l’élément principal, protections contre le croisement du FFD et calcul explicite des coefficients dans les axes de l’écoulement à partir des forces x/y. Les copies locale et jony3 ne sont pas équivalentes. Les cibles CL des fichiers racine diffèrent également : 2,52 localement, 2,62 sur jony3 et 2,70 sur jony4.

| Terminaison du dernier bloc IPOPT sauvegardé | jony3 | jony4 |
| --- | ---: | ---: |
| Niveau acceptable | 12 | 148 |
| Solution optimale | 0 | 4 |
| Limite d’itérations | 1 | 65 |
| Fonction ou dérivée invalide | 3 | 98 |
| Infaisabilité locale | 0 | 3 |
| Échec de restauration | 0 | 1 |
| Terminaison absente de la fin collectée | 1 | 0 |
| Total des fichiers de sortie | 17 | 319 |

Ces nombres portent sur des fichiers, incluant des archives et copies possibles, et non sur autant d’expériences indépendantes. Une terminaison IPOPT acceptable ne certifie ni la convergence CFD, ni le maillage, ni la conservation des contraintes après remaillage.

Le CSV local conserve 400 paires CL/CD, avec CL entre 2,5714 et 3,3930. Sa meilleure finesse tabulée vaut environ 10,14 à CL 3,07035 et CD 0,302892. Le collecteur local extrait des évaluations depuis les logs sans filtre d’acceptation des itérés ou de validation CFD : ce classement est exploratoire. Les fichiers de bacs locaux affichent les bornes avec une seule décimale malgré un pas possible de 0,05, ce qui produit des intervalles visuellement confondus.

Le CSV actuellement présent sur jony4 est différent : 4 606 paires, CL entre 1 et 2,97463, avec une meilleure finesse tabulée d’environ 17,08 à CL 2,13941 et CD 0,125292 dans `rearNaca0009/ratio1.25/iter7`. Cette valeur ne constitue pas un optimum validé ; les deux CSV ne couvrent pas le même corpus, et le collecteur ne certifie pas les évaluations. Le relevé chiffré est sauvegardé dans `jony4_csv_summary.json` avec les preuves de l’audit.

Les coefficients des anciennes campagnes utilisent notamment `A0 = 0.1 * len(profiles)`, tandis que `codex` fixe sa surface de référence à 0,1 m². Vitesses, géométrie, fluide, conditions et modèle diffèrent également. Les CL des projets ne forment pas un classement commun.

### multiProfile moga

La campagne Dakota/MOGA locale conserve 735 évaluations tabulées et un lancement d’évaluation 736 à la fin de `dakota.out`, sans preuve de fin de campagne. Le script Dakota utilise dix paramètres géométriques et deux objectifs sans gradients : le post-traitement retourne `-CL` et CD.

**Défaut de qualification dans le post-traitement local :** `templateDir/post.py` lit la dernière ligne CL et CD sans vérifier la convergence ; en cas d’exception il écrit `[0, 0]`. Une valeur de traînée nulle peut rendre un échec attractif dans un problème multiobjectif. Le lanceur shell ne garantit pas non plus un arrêt à chaque erreur intermédiaire. Ces faits ne prouvent pas que les 735 lignes existantes sont erronées ; ils empêchent d’accepter automatiquement leur front de Pareto.

### incompressible unsteady

Le cas combine un point de croisière stationnaire `DASimpleFoam` et un point de forte portance `DAPimpleFoam` avec adjoint instationnaire. Le log conservé se termine par une violation de segmentation PETSc, signal 11, puis un abandon MPI, code 59. Le même driver est présent, avec la même empreinte, localement et sur jony3/jony4.

**Incohérence d’objectif à clarifier avant toute reprise :** la ligne 247 déclare `scenario_cruise.aero_post.CD` avec `scaler=-1.0`, ce qui maximise CD lors d’une minimisation. Si l’objectif voulu est la réduction de traînée en croisière, le signe est incorrect. Aucun résultat d’optimisation instationnaire aboutie n’est établi ici.

## Projet codex de portance maximale

Le projet optimise un profil principal et un volet en air, à 50 m/s, avec RANS stationnaire Spalart–Allmaras, FFD, incidence et position du volet. Snappy reste la référence autorisée. Les expériences Gmsh et hybrides constituent l’historique.

| CL | Statut et portée |
| ---: | --- |
| 4,08329715 | Ancien résultat d’août, accepté par les critères d’alors ; champs de branche absents pour une reprise exacte |
| 3,39442918 | Checkpoint snappy ancien, bundle portable conservé |
| **3,39469315** | **Référence du 5 octobre**, 17 096 cellules, incidence 14,82286°, bundle local vérifié |
| 3,40430726 | Candidat c1 du 8 octobre, gain de 0,00961, validé à l’époque mais non promu ; chemin de calcul distant absent aujourd’hui |
| 3,29774548 | Autre checkpoint Gmsh, modèle discret distinct ; comparaison directe avec snappy non qualifiée |

Les différences après remaillage dominent certains gains : une perturbation de 3 mm a entraîné environ −0,095 de CL lors d’un changement de topologie snappy. Le candidat c1 ne suffit donc pas à démontrer une amélioration robuste. Les champs au même point de fonctionnement, la branche initiale et l’identité du maillage doivent accompagner toute comparaison.

Le runner enregistre T00 à T08 comme terminées ; T09 est la tentative courante en attente de validation, avec un résultat scientifique `blocked` et `go=false`. T08 a duré environ 925,5 s et s’est arrêté à son premier gate : 2 cas complets, 9 rejetés et 42 non exécutés sur 53. Six directions obligatoires n’ont pas de données. La clôture d’exécution de T08 n’est pas une validation des gradients. La suite du contrôleur de topologie reste à construire selon le plan.

### Réparations du 11 novembre et portée de leur validation

Les diagnostics conservés identifient quatre défauts importants : dérivée IDWarp incohérente avec sa déformation lorsque les rotations sont actives ; écrasement d’une contribution de sensibilité GeoGrad ; point de surface susceptible d’appartenir aux deux boîtes FFD selon la décomposition ; fuite de l’angle d’écoulement entre scénarios. La fonction KS de skewness présente aussi une non-différentiabilité au point de départ.

Les réparations locales additionnent les contributions GeoGrad, restaurent le contexte propre à chaque scénario, désactivent les rotations IDWarp par défaut, séparent les boîtes FFD et traitent la skewness comme contrôle de validation plutôt que contrainte différentiable. Les preuves sans CFD montrent des maillages identiques à 1 et 16 rangs, aucune double appartenance FFD, une chaîne de dérivation cohérente avec les différences finies et un audit de déformation passant sur 44 variantes de confiance et 18 variantes de stress.

**La dérivée aérodynamique CL de cette configuration réparée n’est pas encore validée par un nouveau pilote CFD.** Les anciens écarts ne doivent pas être simplement supprimés des rapports. Le pilote prévu emploie un résidu diagnostique de 1e-8 ; il précède la nouvelle préparation de l’étude, la révision des règles de mouvement du domaine lointain et du bruit CL, puis la vérification complète. Le maximum physique global demeure hors de portée de ces résultats locaux RANS.

Sources détaillées : [résultats et décisions, sections 25 et 26](FINDINGS_AND_DECISIONS.md), [handoff](../HANDOFF.md), [gate T09](../logs/analysis/adaptive_topology/derivatives/summary.json), [chaîne réparée](../logs/analysis/adaptive_topology/chain_check/repaired_summary.json).

## Projet hydrofoil 3D et diagnostic des forces

`/home/jony/wingOptim` comporte une optimisation rapide AeroSandbox/NeuralFoil et une chaîne de qualification/correction CFD DAFoam. Une optimisation du modèle rapide ne constitue pas une optimisation corrigée et validée par CFD.

Le diagnostic historique à portance imposée conserve environ 980,816 N de portance et 76,815 N de traînée à 36 nœuds. Son état est `production_accepted=false` : convergence par stabilité des forces, sans convergence résiduelle stricte et avec un maillage rejeté. Ce résultat ne satisfait pas une qualification 3D de précision à 5 %.

### Diagnostic des forces résolu

Le dossier jony3 `~/daFoamDebug` conserve un correctif de direction des forces : la direction initiale était mise en cache alors que l’incidence évoluait. Sur le champ historique au temps 974, l’ancien log donnait 73,0784 N, contre 81,6111 N après intégration des champs, soit une sous-estimation de 10,455 % du total reconstruit.

`results/force_fix_validation/validation.json` déclare tous ses contrôles réussis : traînée 81,611106 N, portance 980,079550 N et CD 0,0147624844. Les deux manifestes avant/après des 64 fichiers de champs sont identiques. Il s’agit d’une validation du correctif d’intégration/projection, distincte de la validation physique du maillage. Le README final identifie la direction mise en cache ; l’hypothèse initiale de turbulence périmée dans le briefing est dépassée.

### Qualification du modèle de paroi et des maillages

La campagne de tendances du 12 octobre a achevé 30 entrées : 25 nouveaux calculs à portance égale et 5 références réutilisées. Les variantes SST à y+ 40 et 60 restent proches du SST résolu en niveau de traînée, respectivement −0,35 à −0,62 % et −1,19 à −1,51 % sur cinq géométries. Mais l’augmentation de cambrure augmente la traînée du SST résolu et diminue celle des variantes de paroi. L’inversion persiste dans les raffinements étudiés ; les deux candidats échouent au critère de tendance prévu. Les tendances d’épaisseur sont cohérentes. La cause physique ou de modélisation de la différence de cambrure reste ouverte.

Sur les 30 états finaux, 29 convergent strictement en résidus et les 30 passent la stabilité des forces. Les deux nouveaux contrôles SA du criblage précédent ont au contraire échoué à converger à 20 000 itérations, avec un cycle de traînée que l’échantillonnage toutes les 20 itérations pouvait masquer.

Aucun maillage 3D ne passe la qualification : l’essai snappy est rejeté avant les couches ; les essais cfMesh restent rejetés ou incomplets ; Netgen atteint 1 988 120 cellules dans le demi-domaine mais échoue en symétrie et en qualité. Son maximum de non-orthogonalité vaut 87,92° pour une limite de 65°, avec 1 671 cellules sous-déterminées et 112 faces à faible poids d’interpolation. Le défaut de symétrie atteint 4,236 µm. Les défauts sévères de non-orthogonalité se concentrent près de l’extrémité, mais une correction de symétrie seule ne résoudrait pas l’ensemble.

Les étapes D3 de convergence de maillage et E3 d’optimisation corrigée CFD restent bloquées. Certains marqueurs `.DONE` enregistrent une exécution ou un lancement, sans acceptation numérique. L’état synthétique et les rapports ont priorité sur ces marqueurs isolés.

Sources locales : [état de wingOptim](/home/jony/wingOptim/PROJECT_STATE_20261008.md), [revue des tendances](/home/jony/wingOptim/mesh_improvement/runs/record_20260823T125015Z/wall_geometry_trends_20261012/review/REVIEW.md). Les preuves distantes sélectionnées sont conservées dans le relevé `jony3.json` de cet audit.

## Priorités de reprise

1. **Consolider les copies avant tout calcul.** Sauvegarder les sources locales réparées et les changements propres à jony4 ; conserver les bundles vérifiés et retrouver, si possible, les sorties distantes manquantes. Préparer un nouveau snapshot identifié sur jony3 après vérification des ressources, plutôt que lancer depuis son ancien checkout.
2. **Terminer la qualification des gradients de codex.** Exécuter d’abord le pilote CL sur la configuration réparée, puis réviser et re-préparer l’étude complète avec les seuils déclarés. Garder T09 fermé tant que ses conditions scientifiques ne sont pas satisfaites.
3. **Qualifier les anciens classements.** Séparer les itérés acceptés des essais, les sorties IPOPT des validations CFD et les différentes normalisations ; neutraliser les faux résultats de MOGA avant une éventuelle nouvelle campagne. Préserver la version jony4 qui calcule explicitement les axes des forces.
4. **Pour le 3D, résoudre les verrous identifiés.** Retrouver ou reconstruire les données nécessaires au diagnostic Netgen ; isoler une modification locale du maillage avec les seuils inchangés ; analyser séparément le couple référence/cambrure accrue avant de qualifier le traitement de paroi et lancer D3.
5. **Avant de reprendre l’instationnaire, clarifier son objectif et reproduire son plantage sur un cas borné.** Le log actuel ne permet pas d’attribuer la segmentation à une cause précise.

Ces étapes sont des recommandations issues de l’audit ; aucune nouvelle campagne n’est démarrée.

## Vérifications et limites de couverture

Le contrôle projet `bash codex/migration/check_project.sh` a réussi : compilation syntaxique Python, syntaxe shell, scripts de régression et vérification du bundle ancien. Les 33 suites unittest recensent 570 tests, dont 569 réussis et 1 ignoré ; les assertions autonomes de politique de validation passent aussi. Le bundle du 5 octobre a été vérifié séparément : 37 fichiers, 2 565 206 octets. Le bundle ancien compte 2 334 fichiers et 46 213 294 octets, vérifiés localement et sur jony3. Ces contrôles établissent l’intégrité et le fonctionnement des outils testés, sans nouveau résultat CFD.

La collecte indexe 2 031 fichiers de rapports et sorties sélectionnés entre les copies locale, jony3 et jony4. Les fins de logs sont limitées à 12 000 octets ; les rapports JSON sélectionnés sont lus intégralement sous 300 000 octets. Les dossiers de champs, décompositions, caches et maillages volumineux sont exclus de ce parcours. Des recherches supplémentaires ont repéré les projets et contrôlé les chemins de reprise cités. Les comptes portent sur les fichiers présents, sans déduplication scientifique des archives.

L’absence de cas sur jony1 concerne les arborescences personnelles et emplacements standards inspectés ; aucun inventaire de disques hors ligne ou de sauvegardes externes n’a été effectué. Les champs CFD n’ont pas été recalculés et les bibliothèques solveur n’ont pas été réauditées. Les corrections et nouveaux défauts signalés nécessitent leur propre validation avant une reprise productive.
