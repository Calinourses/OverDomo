# Donner à ce programme le look d'OverDomo

Refais l'apparence de ce programme pour qu'il ait l'air de la même famille qu'OverDomo. **Ne change que l'apparence** : toutes ses fonctions, ses réglages, ses fichiers et ses raccourcis doivent marcher comme avant.

## 1. Avant de commencer

1. Regarde `Z:\programme\OverDomo\look\apercu.png` : c'est le résultat à atteindre.
2. Lis les consignes de ce projet (`CLAUDE.md`, `README.md` ou `LISEZMOI.md`), puis repère le langage, la bibliothèque de fenêtres et tous les écrans.
3. Fais une capture de chaque écran actuel, pour comparer à la fin.
4. Le code d'origine est dans `Z:\programme\OverDomo` : `overdomo\themes.py` (couleurs), `overdomo\dessin.py` (dessins), `overdomo\fenetre.py` (disposition), `outils\fabriquer_icone.py` (icône). **Lis-le, ne le modifie jamais.** Si une valeur de ce texte diffère du code, c'est le code qui a raison.

Garde le langage et la bibliothèque actuels :

- **Python avec tkinter ou customtkinter** : copie `themes.py` et `dessin.py` dans ce projet, puis adapte-les.
  - `dessin.py` a besoin de `customtkinter`, de `Pillow` et d'un module `config` qui contient `DOSSIER`, le dossier des réglages (un `Path`).
  - Dans `Barre.dessiner`, remplace « Over », « Domo » et l'icône `MAISON` par ceux du programme. Dans `Entete.dessiner`, remplace « Connecté / Non connecté » par l'état utile ici, ou enlève la pastille.
  - Si la fenêtre est en tkinter simple (`tk.Tk`), `echelle` plante : remplace son contenu par `return element.winfo_fpixels("1i") / 96` et enlève l'import de `customtkinter`.
  - Enlève ce qui ne sert pas (roue des couleurs, prise, climatiseur…).
- **PySide6, WinForms, WPF ou autre** : redessine les mêmes éléments avec les mesures ci-dessous. Regroupe couleurs et dessins dans un ou deux fichiers, sans les répéter dans chaque écran. N'ajoute pas de grosse bibliothèque.
- **Déjà des thèmes dans ce projet** : garde le système en place, complète les couleurs manquantes et conserve le thème choisi par l'utilisateur.

Les mesures sont en pixels à 100 % : multiplie-les par l'échelle de Windows.

## 2. Couleurs

Thème par défaut : **Iron Man**. Les autres se choisissent dans les réglages, s'appliquent tout de suite et restent mémorisés.

| Thème | Fond | Panneau | Bordure | Texte | Pâle | Titre | Action | Alerte | Actif |
|---|---|---|---|---|---|---|---|---|---|
| Classique | `#1E1E22` | `#2E2E34` | `#46464E` | `#EBEBF0` | `#96969F` | `#EBEBF0` | `#6EAAFF` | `#F0AA32` | `#5ADC78` |
| Windows classique | `#F0F0F0` | `#FFFFFF` | `#ADADAD` | `#1A1A1A` | `#6D6D6D` | `#003399` | `#0078D7` | `#CA5010` | `#107C10` |
| Dark | `#202020` | `#2B2B2B` | `#454545` | `#FFFFFF` | `#9D9D9D` | `#FFFFFF` | `#4CC2FF` | `#FFB900` | `#6CCB5F` |
| Iron Man | `#140709` | `#24100F` | `#5C0B10` | `#F3E9DA` | `#9C8B82` | `#E8B547` | `#C81E25` | `#E8B547` | `#6FE6FF` |
| Captain America | `#0A1220` | `#13203A` | `#2A3F66` | `#EEF2F8` | `#8E9BB3` | `#D8DEE9` | `#3D7BD9` | `#E8434F` | `#D8DEE9` |
| Spider-Man | `#10090C` | `#1D1016` | `#4A1420` | `#F2ECEE` | `#9A8C92` | `#E33A47` | `#2F63DB` | `#E33A47` | `#C9D1DC` |
| Hulk | `#0B110B` | `#142014` | `#2C4A2A` | `#EAF3E6` | `#8EA08A` | `#5BC23F` | `#8E4EC6` | `#B7F04A` | `#5BC23F` |
| Thor | `#0C0F15` | `#161B24` | `#333D4E` | `#EDF1F7` | `#8F9AAD` | `#AAB4C3` | `#B5202A` | `#E0B84A` | `#7FC8FF` |
| Black Panther | `#0B0A10` | `#16141F` | `#3A3354` | `#ECEAF4` | `#928CA8` | `#B98CFF` | `#8F6BFF` | `#F0C75E` | `#8F6BFF` |
| Doctor Strange | `#0F0B14` | `#1B1422` | `#3D2A4A` | `#F1ECF5` | `#9A8FA6` | `#FF8A2A` | `#2D5FA8` | `#FFB347` | `#FF8A2A` |
| Wolverine | `#0B0F1A` | `#141B2C` | `#2B3A5E` | `#F3F1E6` | `#9A9886` | `#F5C400` | `#1F4FBF` | `#F5C400` | `#C9CED6` |
| Deadpool | `#0D0A0A` | `#1A1212` | `#4A1414` | `#F2E9E9` | `#998A8A` | `#E53935` | `#A5101A` | `#E53935` | `#D9D9D9` |

- **Action** : bouton principal, onglet choisi, lignes lumineuses. **Titre** : icônes, bords des cartes, titres de section. **Actif** : curseurs, messages de réussite. **Alerte** : erreurs. **Pâle** : textes secondaires.
- **Vert « allumé »** : `#35D66B`, ou `#107C10` sur un thème clair.
- « Action à 40 % » veut dire : 40 % de cette couleur mélangés à 60 % du **fond** du thème.
- Aucune couleur écrite en dur dans un écran : toujours celles du thème.

## 3. Textes et icônes

- Police **Segoe UI** : 13 pour le texte, 12 pour les détails, 14 gras pour le nom d'une carte, 13 gras pour un titre de section, 30 gras italique pour le titre de la page.
- Icônes au trait de la police **Segoe MDL2 Assets**, dans la couleur Titre. Pas d'emoji.
- Phrases courtes en français, avec les accents, en tutoyant.

## 4. Disposition

**Menu à gauche, 200 de large, sur toute la hauteur**
- Fond : dégradé vertical du Fond (en haut) à Action 40 % (en bas). Trait vertical de 1 à droite, Action 70 %.
- Icône du programme de 42, centrée à 42 du haut. Son nom en gras 23, centré à 86 : « Over » en Texte, la suite en Titre.
- Onglets à partir de 128, un tous les 50 : bouton biseauté de 42 de haut, à 10 des bords ; icône de 19 centrée à 38 ; nom en 15 à partir de 62.
- Onglet choisi : dégradé Action 90 % → 45 %, bord Action, icône et texte blancs, en gras. Survolé : Action 40 % → 20 %.
- Dessous, si la place le permet : deux lignes brisées lumineuses (Action) et le médaillon rond au milieu : les deux ours du logo dans une couronne de 10 segments (`overdomo/medaillon.py`, le même dans toute la gamme Over).

**En-tête, 92 de haut**
- Le Fond se teinte d'Action 35 % vers la droite, avec des lignes brisées lumineuses à droite et un trait de 1 en bas (Action 60 %).
- Icône de la page de 40, centrée à 46 du bord ; titre à 84 ; sous-titre d'une ligne en italique 13, Pâle.
- À droite, une pastille d'état arrondie de 24 de haut : point et texte gras 11.

**Page** : marges de 20 sur les côtés. Une ligne de message en bas, qui s'efface seule après 5 secondes (Actif), ou 9 secondes pour une erreur (Alerte).

Petit programme à un seul écran : garde l'en-tête et les cartes, et n'ajoute pas de menu vide.

## 5. Éléments

**La forme commune** est un rectangle aux coins **coupés**, pas arrondis : grande coupe en haut à gauche et en bas à droite, petite coupe aux deux autres coins.

- **Bouton** : 34 de haut, au moins 96 de large, coupes d'un tiers de la hauteur et de 3.
  - Principal : dégradé Action 85 % → 45 %, bord Action, texte blanc en gras. Survol : 100 % → 70 %.
  - Ordinaire : dégradé Bordure 35 % → 10 %, bord Titre 60 %, texte normal. Survol : 90 % → 50 %, bord 95 %.
  - Désactivé : bord Titre 25 %, texte Pâle.
- **Carte** : 80 de haut, coupes de 16 et 5, fond Panneau.
  - Bord Titre, vif dans les deux grands coins coupés et à 30 % entre les deux, avec un léger halo. Survol : 80 % entre les deux.
  - À gauche, une lueur douce de couleur Titre, plus forte quand la carte est allumée ou choisie, et un médaillon rond de 44 centré à 38, avec une icône de 20.
  - Nom à 72 du bord, détail dessous en Pâle. À droite : interrupteur de 40 × 22, trait fin, flèche.
  - La flèche ouvre le détail, l'interrupteur agit. Sans interrupteur, toute la carte s'ouvre.
- **Interrupteur** : pilule. Allumé : vert à 45 %, bord vert, rond blanc à droite. Éteint : Pâle à 12 %, rond Pâle à gauche. Inconnu : rond au milieu.
- **Petite case** (listes, résultats) : 36 de haut, une rangée tous les 42, 8 entre les colonnes, fond Bordure 30 % (survol 55 %), bord Titre 30 % (survol 70 %). Icône, nom en gras 13, détail en 12.
- **Panneau** (réglages, détails) : fond Panneau, coins arrondis de 8, bord de 1 Titre 50 %, marges intérieures de 20 et 16. Une ligne par réglage : nom en gras et explication Pâle à gauche, commande à droite.
- **Champ de texte** : 34 de haut, coins de 4, fond Bordure 40 %, bord Bordure.
- **Choix parmi 2 à 4 valeurs** : boutons côte à côte, le choisi en Action 60 %.
- **Curseur** : rail Bordure, partie remplie Actif, bouton rond Texte.
- **Bandeau d'avis** (mise à jour, connexion) : fond Fond, bord de 1 Actif ou Action, texte à gauche, boutons à droite.

## 6. Confort

- **Pas de barre de défilement** quand on peut l'éviter : adapte le nombre de colonnes à la fenêtre, puis passe à des pages « ‹ 1 / 3 › ». Exception : longs textes et grands tableaux.
- **Aucun nom coupé** : passe sur deux lignes, réduis un peu le texte, et n'utilise « … » qu'en dernier recours.
- Interrupteurs plutôt que deux boutons « Allumer / Éteindre ». Évite les listes déroulantes : préfère des cases visibles ou une recherche en direct.
- Peu d'éléments à l'écran, bien alignés, avec de l'air entre eux.
- La fenêtre ne se fige jamais : les tâches longues se font en arrière-plan. Un clic se voit tout de suite, avec retour en arrière et message si l'action échoue.
- Garde en mémoire les images dessinées, pour que survol et redimensionnement restent fluides.
- Conserve l'utilisation au clavier si le programme la permet déjà.

## 7. Icône

Reprends la plaque commune de `outils\fabriquer_icone.py` (fonction `armure` : plaque rouge, cadre doré). Au centre, remplace la maison par un symbole simple de ce programme, doré avec une lumière cyan. Fais un `.ico` de 16 à 256 et utilise-le pour la fenêtre, l'exécutable, l'installateur et les raccourcis. Si l'icône est déjà dans ce style, garde-la.

## 8. Vérifier avant de dire que c'est fini

1. Lance les tests du projet et compile-le si c'est prévu.
2. Ouvre le vrai programme et capture chaque écran : taille normale, taille minimale, puis thèmes Iron Man et Windows classique (clair).
3. Compare avec `apercu.png` et avec les captures du début : rien de coupé, rien de superposé, aucune fonction disparue.
4. Contrôle chaque bouton sans déclencher d'action risquée (suppression, envoi, achat).
5. Montre-moi les captures avant et après. Ne publie pas de nouvelle version sans mon accord.

Si un écran ne peut pas suivre ces règles sans perdre une fonction, garde la fonction et explique-moi pourquoi.
