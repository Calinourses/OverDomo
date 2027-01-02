# OverDomo

Pilote ta maison depuis ton PC : lumières et objets par Google Assistant, enceintes Google directement par le réseau local. La radio et les podcasts s'écoutent aussi sur le PC.

## Installer

Lance `dist\OverDomo-Setup-X.Y.Z.exe`. OverDomo s'installe dans `C:\Program Files\OverDomo`, avec un raccourci dans le menu Démarrer et, si tu laisses la case cochée, sur le Bureau. Python n'est pas nécessaire.

Windows peut afficher « Windows a protégé votre ordinateur », car le fichier n'a pas de certificat commercial : **Informations complémentaires**, puis **Exécuter quand même**.

Le menu **Thème**, dans l'onglet **Réglages**, propose les 12 thèmes de Souris numérique.

Les enceintes fonctionnent tout de suite. Pour les lumières et objets, connecte Google.

## Connecter Google (une seule fois)

Utilise le compte Google de l'application Google Home. Les intitulés de la console peuvent varier un peu.

1. Sur https://console.cloud.google.com, crée un projet, par exemple « OverDomo ».
2. Dans la bibliothèque d'API, active **Google Assistant API**.
3. Dans **Google Auth Platform**, renseigne le nom de l'application et ton e-mail, et choisis l'audience **Externe**.
4. Dans **Audience**, clique sur **Publier l'application**. En mode test, il faudrait se reconnecter tous les 7 jours.
5. Dans **Clients**, crée un client de type **Application de bureau** et télécharge son fichier JSON.
6. Dépose ce fichier `client_secret….json` dans `C:\Users\<ton nom>\.overdomo`.
7. Dans OverDomo, clique sur **Connecter Google**. Google signale une application non validée : c'est la tienne, tu peux continuer via les paramètres avancés.

Un nouveau client peut mettre quelques heures à être actif. Si l'autorisation échoue sans explication, passe la page Google en français ou en anglais.

### Changer de compte

**Réglages**, **Compte de la maison**, puis **Changer de compte** : écris l'adresse du compte, puis tape son mot de passe sur la page de Google. OverDomo ne voit jamais ce mot de passe. Le nouveau compte doit faire partie de la maison : invite-le dans l'application Google Home, puis accepte l'invitation avec lui. Sinon, Google ne répond à aucune question sur tes appareils, et OverDomo l'indique. Si l'application est restée en mode test, ajoute aussi son adresse dans **Audience**, **Utilisateurs tests**.

### Un autre compte pour les enceintes

Si ton abonnement YouTube Music Premium est sur un autre compte que celui de la maison, va dans **Réglages**, **Compte des enceintes**, puis **Choisir un autre compte**. Ce compte lance seulement la musique et les radios demandées à Google sur tes enceintes ; les lumières et les objets gardent celui de la maison. Il doit faire partie de la maison où sont les enceintes, et des **Utilisateurs tests** si l'application est restée en mode test. **Retirer ce compte** revient à un seul compte pour tout.

## Les onglets

Chaque page tient à l'écran, sans ascenseur. Si la fenêtre est petite, **Suivant** affiche les autres tuiles.

- **Son** : choisis une enceinte ou **Mon PC** en haut, puis règle le volume, la lecture et l'arrêt automatique. En dessous, cherche une radio, un podcast ou une musique. **Toutes** lance la même radio ou le même podcast partout, ou arrête tout.
- **Playlist** : les titres de tes chanteurs favoris, où les écouter, et leur copie sur YouTube Music. **Mes playlists** montre toutes celles de ton compte YouTube Music.
- **Lumière** : une tuile par pièce. L'interrupteur commande toute la pièce, et celui du haut toutes les lampes : il éteint tout si au moins une est allumée ; la flèche **›** montre ses lampes, et la flèche d'une lampe ouvre sa roue des couleurs, sa luminosité et son blanc. **Couleurs de la pièce** règle toutes les lampes allumées à la fois. Google n'accepte que des noms de couleurs : OverDomo envoie la teinte la plus proche parmi 36, ou parmi 8 si Google ne comprend pas le nom de la lampe en anglais.
- **Autres** : climatiseurs, télévisions et prises. La flèche **›** ouvre les réglages d'un climatiseur ou d'une télévision.
- **Réglages** : thème, image du menu, liste des appareils, vérification vocale et mises à jour.

Un interrupteur au milieu veut dire que l'état est inconnu : le premier clic allume.

L'interrupteur change dès le clic, sans attendre Google. La lampe suit environ deux secondes plus tard, le temps que Google réponde ; toutes celles d'une pièce sont commandées en même temps. Si Google refuse, l'interrupteur revient en arrière et un message dit pourquoi.

## Radio, podcast, musique

Dans **Son**, choisis **Radio**, **Podcast** ou **Musique**. Chaque catégorie a sa recherche, ses favoris et ses propositions, communs à toutes les enceintes et au PC.

- **Chercher** : écris quelques lettres, ou un style comme « rock » ou « histoire ». Les résultats suivent chaque lettre, et Entrée lance le premier.
- **Garder** : l'étoile ajoute aux favoris. Efface la recherche (Échap) pour les retrouver.
- **Découvrir** : **Pour toi** propose ce qui ressemble à tes favoris. Ce sont les radios francophones et les podcasts les plus écoutés dans les mêmes styles, et les artistes proches de ceux que tu aimes.

Un clic lance la radio, le dernier épisode du podcast, l'artiste ou le titre. La flèche **›** d'un podcast montre ses 20 derniers épisodes. Pour la musique, choisis **Spotify** ou **YouTube Music** à droite du champ : OverDomo retient ton choix, et Google lance la musique sur l'enceinte.

### Ma playlist

L'onglet **Playlist** réunit tout. Dès qu'un artiste est en favori, elle contient jusqu'à 200 titres de tes chanteurs favoris, et d'eux seuls, à parts égales. Si tu n'as que des titres en favoris, elle prend leurs chanteurs. Avec peu de chanteurs, elle est plus courte : l'annuaire donne au plus 100 titres pour chacun. OverDomo la garde d'une fois à l'autre.

- **Écouter sur** : clique sur une enceinte ou sur **Mon PC**. Un clic sur une autre y déplace la playlist, au début du titre en cours. Un clic sur un titre démarre à partir de là.
- **Suivre tes favoris** : quand tu ajoutes ou retires un chanteur, la playlist s'adapte toute seule en gardant ses autres titres.
- **Changer les titres** : prend d'autres titres des mêmes chanteurs.

Dans **Son**, **Musique**, un clic sur **Ma playlist** la lance aussi sur l'enceinte choisie, et sa flèche **›** ouvre cet onglet. Pendant l'écoute, **Envoyer vers…** la déplace.

Google ne lance qu'un titre à la fois : OverDomo demande chaque titre à la fin du précédent, et doit donc rester ouvert. Sur une enceinte, chaque titre compte dans les 500 demandes que Google accepte par jour ; sur **Mon PC**, il n'y a pas de limite. Sans YouTube Music Premium, ou Spotify Premium, sur le compte connecté, Google joue une station du même style à la place du titre.

**Toutes** n'a pas de musique, car Google ne la lance que sur une enceinte à la fois.

### Sur YouTube Music

Le même onglet copie la playlist dans ton compte YouTube Music et l'y tient à jour :

- **Envoyer** la crée la première fois, en privé, avec le nom de ton choix.
- **Mettre à jour** y ajoute et en retire ce qui a changé. OverDomo ne touche ni aux titres que tu y ajoutes toi-même, ni à tes autres playlists, et ne remet pas ceux que tu en retires.
- **Renommer** change son nom sur YouTube Music.

Avant le premier envoi, clique sur **Connecter mon compte** :

1. Avec le compte de ton projet Google, active **YouTube Data API v3** : le bouton **Activer YouTube** ouvre la bonne page.
2. Si l'application est restée en mode test, ajoute ton compte YouTube dans **Audience**, **Utilisateurs tests**.
3. Clique sur **Se connecter** et choisis le compte où tu écoutes YouTube Music. Il lui faut une chaîne YouTube.

OverDomo cherche chaque nouveau titre sur YouTube Music, puis l'ajoute : compte quelques secondes par titre, en laissant le programme ouvert. YouTube accepte environ 199 changements par jour, séparément des 500 demandes de Google Assistant. Une mise à jour interrompue se continue plus tard, même après un redémarrage.

### Toutes tes playlists YouTube Music

Onglet **Playlist**, puis **Mes playlists** : toutes celles que tu as créées dans ton compte. Le bouton apparaît une fois ton compte connecté.

- **Créer** : **Nouvelle playlist**, puis un nom par ligne pour en créer plusieurs d'un coup. Elles sont privées, sauf si tu choisis un autre accès.
- **Modifier une playlist** : clique dessus. Change son nom, sa description ou son accès, puis **Enregistrer**. Coche des titres pour les retirer, les mettre au début ou à la fin, ou les **placer avant** un autre.
- **Ajouter des titres** : écris un titre, un artiste, ou colle un lien YouTube, puis Entrée. Chaque clic ajoute un titre à la fin.
- **En changer plusieurs à la fois** : coche-les dans la liste, puis change leur accès, ajoute-leur les mêmes titres ou supprime-les.
- **Supprimer** : OverDomo montre le nom de chaque playlist et attend ta confirmation. C'est définitif, YouTube ne permet pas de les récupérer.

Chaque playlist créée, modifiée ou supprimée, et chaque titre ajouté, retiré ou déplacé, compte pour un changement, parmi les 199 environ que YouTube accepte par jour. Si la limite arrive au milieu, ce qui est fait reste fait, et OverDomo dit où il s'est arrêté. Chercher un titre ne compte pas.

Les playlists enregistrées d'autres personnes et celles que YouTube remplit tout seul, comme « Musique "J'aime" », n'y sont pas. Une playlist toute neuve peut mettre quelques secondes à apparaître ailleurs.

### Écouter sur le PC

Choisis **Mon PC** à côté de tes enceintes. OverDomo retient ce choix.

- **Radio et podcast** : OverDomo les lit lui-même, sans passer par Google. Il doit donc rester ouvert.
- **Sortie** : ce bouton montre tes casques, haut-parleurs et autres sorties audio. Le son change de sortie sans attendre, même pendant une écoute. **Choix de Windows** suit la sortie habituelle du PC. Si la sortie choisie ne répond pas, par exemple un casque éteint, OverDomo garde la précédente et le signale.
- **Volume** : il règle seulement le son d'OverDomo, pas celui des autres programmes.
- **Musique** : un clic sur un artiste ou un titre le lance directement, et **Ma playlist** enchaîne ses titres, comme sur une enceinte. Sur le PC, la musique vient toujours de YouTube Music : Spotify demanderait d'ouvrir un navigateur.

La première fois, YouTube pose une question sur ses cookies : sa fenêtre s'ouvre pour que tu répondes. Pour écouter sans publicité, va dans **Réglages > YouTube Music sur le PC**, connecte ton compte Premium dans la fenêtre, puis ferme-la. OverDomo ne voit pas ton mot de passe. Ce compte peut être différent de celui de ta maison.

OverDomo utilise pour cela le site officiel de YouTube Music, dans une fenêtre placée hors de l'écran. Si YouTube change son site, cette écoute peut cesser de fonctionner jusqu'à une mise à jour d'OverDomo. Elle a besoin de **Microsoft Edge WebView2**, déjà présent dans Windows 11.

## Ranger, renommer, changer de pièce

Dans **Lumière**, **Autres** ou une pièce, clique sur **Organiser** :

- glisse une tuile pour la ranger, ou dépose-la sur **Suivant** pour l'envoyer à la page suivante ;
- le crayon change le nom ou la pièce. Pour créer une pièce, écris simplement son nom.

Google ne laisse pas un programme Windows renommer ou déplacer un appareil : cela n'est possible que dans l'application Google Home. OverDomo garde donc ton changement de son côté et continue d'employer l'ancien nom avec Google, pour que tes commandes marchent toujours. **Réglages**, puis **Google Home** liste ce qu'il reste à changer sur ton téléphone. Une fois que c'est fait, **C'est fait** vérifie que Google connaît les nouveaux noms.

Les enceintes gardent le nom donné dans Google Home.

## Vérifier la commande vocale

**Réglages**, puis **Vérifier mes appareils** demande à Google s'il reconnaît chaque appareil, sans rien allumer. Compte environ une minute. Clique ensuite sur un nom pour savoir quoi dire à voix haute, ou quoi faire s'il n'est pas reconnu.

## Décor du menu

Pour mettre ton image à la place du médaillon aux deux ours : **Réglages**, puis **Image du menu** et **Choisir**. Une image en hauteur, à fond transparent, convient bien. Elle reste sur ton PC.

## Nouveaux appareils

À chaque démarrage, OverDomo demande à Google combien d'appareils il connaît. Si ce nombre augmente, un bandeau l'annonce et propose de mettre la liste à jour. Google ne donne que le nombre, pas le nom. Une nouvelle enceinte apparaît toute seule dans l'onglet **Son**. Un appareil qui en remplace un autre n'est pas remarqué, car le nombre ne change pas.

## Récupérer ses appareils

À refaire seulement quand tu ajoutes un appareil. L'ordre, les noms et les pièces choisis dans OverDomo sont gardés. Clique sur **Mettre à jour la liste** dans **Réglages**, puis :

1. Ouvre Google Home sur le Web et choisis **Appareils**.
2. Déplie chaque groupe avec sa petite flèche.
3. Fais Ctrl+S et enregistre la page (type « Page Web complète »).
4. Choisis ce fichier dans OverDomo.

## Démarrage et désinstallation

**Système** règle le démarrage avec Windows et désinstalle OverDomo, après une confirmation. Les réglages et la connexion à Google sont conservés.

## Mises à jour

OverDomo cherche une nouvelle version au démarrage (GitHub injoignable : nouvel essai après 1 minute, puis 5), puis toutes les 12 heures, dans les publications GitHub de `Calinourses/OverDomo`. Au démarrage, il la propose avec ses nouveautés ; ensuite, un bandeau l'annonce. **Mettre à jour** la télécharge, vérifie sa signature et l'installe après l'accord de Windows. **Système**, puis **Rechercher une mise à jour** vérifie tout de suite. Les réglages sont conservés.

### Publier une nouvelle version

1. Enregistre les changements avec git et envoie-les sur GitHub.
2. Lance `.\Compiler.bat --publier --notes "Ce qui change"`. Ces notes sont montrées dans OverDomo.

La version est la date de fabrication, comme `2026.12.28.1534` : le script l'écrit lui-même. Sur GitHub, elle s'écrit en trois nombres (`v2026.1228.1534`), car les OverDomo jusqu'à la 1.14.0 ne lisent que cette forme.

Le dépôt GitHub doit exister, contenir au moins un commit et être public. Sans `--publier`, le script compile seulement, dans `dist`. Il demande Python et Inno Setup 6.

**Sauvegarde `C:\Users\<ton nom>\.overdomo-dev\cle_signature.pem` et ne la partage jamais.** Sans elle, les OverDomo déjà installés refuseront tes nouvelles versions.

## Depuis le code source

```powershell
.\OverDomo.bat
.\OverDomo.bat dire "éteins toutes les lumières"
.\OverDomo.bat enceintes
```

## Limites

- Les états sont lus au démarrage et avec **Actualiser**, pas en continu : Google limite le nombre de demandes par jour. Au-delà, il cesse de répondre un moment, et OverDomo le signale.
- Google ne dit pas quelles lampes gèrent l'intensité ou la couleur : les réglages sont proposés pour toutes.
- Alarmes, égaliseur, Bluetooth et Ne pas déranger des enceintes restent réservés à l'application Google Home.
- Sans abonnement Premium, Spotify et YouTube Music jouent une station dans le style du titre ou de l'artiste demandé, pas forcément le titre exact. Pour YouTube Music, l'abonnement doit être actif sur le compte utilisé pour les enceintes. Spotify doit être associé dans l'application Google Home.
- Une radio absente de la liste est lancée par Google, avec Radioplayer ou TuneIn (parfois après une publicité). Les podcasts sont lus directement depuis leur flux public : par cette API, Google n'a pas voulu les lancer avec Spotify.
- Les routines ne se lancent pas par cette API.
- Google remplace l'Assistant par Gemini. Aucune date d'arrêt n'a été trouvée pour cette API en décembre 2026, mais elle pourrait fermer.

## Données

Ce que tu écris dans la recherche, les styles de tes favoris et tes artistes favoris sont envoyés à des annuaires publics, sans compte ni nom : Radio Browser pour les radios, Apple pour les podcasts, Deezer pour la musique.

Réglages, favoris, liste des appareils, adresse du compte et jeton Google sont dans `C:\Users\<ton nom>\.overdomo`. La connexion à YouTube Music y est aussi, dans le dossier `youtube`. La désinstallation ne les supprime pas. « Ma playlist » est dans `playlist.json`, et ce qui en est déjà sur YouTube Music dans `import.json`. Ne partage ni `token.json`, ni `token_enceintes.json`, ni `token_youtube.json`, ni `client_secret….json`. Pour révoquer l'accès : https://myaccount.google.com/connections.

## Tests

```powershell
& "$HOME\.overdomo\venv\Scripts\python.exe" -m unittest discover -s tests
```
