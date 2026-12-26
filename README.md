# OverDomo

Pilote ta maison depuis ton PC : lumières et objets par Google Assistant, enceintes Google directement par le réseau local.

## Installer

Lance `dist\OverDomo-Setup-X.Y.Z.exe`. OverDomo s'installe dans `C:\Program Files\OverDomo`, avec un raccourci dans le menu Démarrer et, si tu laisses la case cochée, sur le Bureau. Python n'est pas nécessaire.

Windows peut afficher « Windows a protégé votre ordinateur », car le fichier n'a pas de certificat commercial : **Informations complémentaires**, puis **Exécuter quand même**.

OverDomo s'ouvre dans le navigateur, uniquement sur ce PC. Fermer l'onglet ne l'arrête pas : utilise **Quitter OverDomo** en bas de la page.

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

## Ajouter un appareil

Donne-lui le nom que tu utilises à voix haute, article compris : « la lumière du salon ». OverDomo envoie alors « allume la lumière du salon ». Le champ du haut accepte n'importe quelle phrase.

## Mises à jour

OverDomo cherche une nouvelle version au démarrage, puis toutes les 12 heures, dans les publications GitHub de `Calinourses/OverDomo`. Le bouton **Mettre à jour** la télécharge, vérifie sa signature et l'installe après l'accord de Windows. Les réglages sont conservés.

### Publier une nouvelle version

1. Change `VERSION` dans `overdomo/__init__.py`, par exemple `1.1.0`.
2. Enregistre les changements avec git et envoie-les sur GitHub.
3. Lance `.\Compiler.bat --publier`.

Le dépôt GitHub doit exister, contenir au moins un commit et être public. Sans `--publier`, le script compile seulement, dans `dist`. Il demande Python et Inno Setup 6.

**Sauvegarde `C:\Users\<ton nom>\.overdomo-dev\cle_signature.pem` et ne la partage jamais.** Sans elle, les OverDomo déjà installés refuseront tes nouvelles versions.

## Depuis le code source

```powershell
.\OverDomo.bat
.\OverDomo.bat dire "éteins toutes les lumières"
.\OverDomo.bat enceintes
```

## Limites

- L'Assistant ne communique pas l'état des lampes : OverDomo affiche sa réponse, quand il y en a une, pas l'état réel.
- Les routines et la musique (Spotify, YouTube Music…) ne se lancent pas par cette API. Tu peux mettre en pause ou régler une musique déjà lancée sur l'enceinte.
- Google remplace l'Assistant par Gemini. Aucune date d'arrêt n'a été trouvée pour cette API en décembre 2026, mais elle pourrait fermer. Le successeur, Home MCP, demande un abonnement Google Home Premium Advanced.

## Données

Réglages, radios et jeton Google sont dans `C:\Users\<ton nom>\.overdomo`. La désinstallation ne les supprime pas. Ne partage ni `token.json` ni `client_secret….json`. Pour révoquer l'accès : https://myaccount.google.com/connections.

## Tests

```powershell
& "$HOME\.overdomo\venv\Scripts\python.exe" -m unittest discover -s tests
```
