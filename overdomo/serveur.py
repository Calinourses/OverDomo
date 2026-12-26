"""Interface web, accessible uniquement depuis cet ordinateur."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import VERSION, OverDomoError, config
from .assistant import phrase

PAGE = Path(__file__).with_name("page.html")


class Application:
    def __init__(self, assistant, enceintes, maj, quitter):
        self.assistant, self.enceintes = assistant, enceintes
        self.maj, self.quitter = maj, quitter
        self._verrou = threading.Lock()

    def etat(self) -> dict:
        c = config.charger()
        maj = self.maj.disponible
        return {
            "application": "OverDomo",
            "version": VERSION,
            "maj": maj["version"] if maj else None,
            "connecte": self.assistant.connecte(),
            "appareils": c["appareils"],
            "radios": [r["nom"] for r in c["radios"]],
            "enceintes": self.enceintes.lister(),
        }

    def executer(self, chemin: str, d: dict) -> dict:
        if chemin == "/api/connexion":
            self.assistant.connecter()
            return {"reponse": "Google est connecté."}
        if chemin == "/api/maj/verifier":
            version = self.maj.verifier()
            return {"reponse": f"La version {version} est disponible." if version else "OverDomo est à jour."}
        if chemin == "/api/maj/installer":
            self.maj.installer()
            self.quitter()
            return {}
        if chemin == "/api/quitter":
            self.quitter()
            return {}
        if chemin == "/api/dire":
            return {"reponse": self.assistant.dire(str(d["texte"]))}
        if chemin == "/api/appareil":
            texte = phrase(str(d["nom"]), d["action"], d.get("valeur"))
            return {"commande": texte, "reponse": self.assistant.dire(texte)}
        if chemin == "/api/enceinte":
            valeur = d.get("valeur")
            if d["action"] == "radio":
                valeur = next((r for r in config.charger()["radios"] if r["nom"] == valeur), None)
                if valeur is None:
                    raise OverDomoError("Radio inconnue.")
            self.enceintes.commander(d["id"], d["action"], valeur)
            return {}
        if chemin in ("/api/ajouter", "/api/retirer"):
            nom = str(d["nom"]).strip()
            if not nom:
                raise OverDomoError("Donne un nom à l'appareil.")
            with self._verrou:
                c = config.charger()
                autres = [a for a in c["appareils"] if a["nom"].lower() != nom.lower()]
                if chemin == "/api/ajouter":
                    if len(autres) != len(c["appareils"]):
                        raise OverDomoError(f"« {nom} » existe déjà.")
                    autres.append({"nom": nom, "variable": bool(d.get("variable"))})
                config.enregistrer({**c, "appareils": autres})
            return {}
        raise LookupError(chemin)


def creer_serveur(app: Application, port: int) -> ThreadingHTTPServer:
    class Requete(BaseHTTPRequestHandler):
        def _repondre(self, code, corps, type_="application/json"):
            if not isinstance(corps, bytes):
                corps = json.dumps(corps, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", type_ + "; charset=utf-8")
            self.send_header("Content-Length", str(len(corps)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(corps)

        def _hote_autorise(self) -> bool:
            # Bloque les sites tiers qui viseraient ce serveur local (DNS rebinding).
            p = self.server.server_address[1]
            if self.headers.get("Host") in (f"127.0.0.1:{p}", f"localhost:{p}"):
                return True
            self._repondre(403, {"erreur": "Accès refusé."})
            return False

        def _traiter(self, action):
            try:
                self._repondre(200, action())
            except OverDomoError as e:
                self._repondre(400, {"erreur": str(e)})
            except LookupError:
                self._repondre(404, {"erreur": "Requête inconnue ou incomplète."})
            except (ValueError, TypeError, AttributeError):
                self._repondre(400, {"erreur": "Valeur invalide."})

        def do_GET(self):
            if not self._hote_autorise():
                return
            if self.path == "/":
                self._repondre(200, PAGE.read_bytes(), "text/html")
            elif self.path == "/api/etat":
                self._traiter(app.etat)
            else:
                self._repondre(404, {"erreur": "Page inconnue."})

        def do_POST(self):
            if not self._hote_autorise():
                return
            # Un formulaire d'un autre site ne peut pas envoyer ce type sans accord CORS.
            if self.headers.get("Content-Type") != "application/json":
                return self._repondre(415, {"erreur": "JSON attendu."})

            def action():
                taille = min(max(int(self.headers.get("Content-Length", 0)), 0), 65536)
                return app.executer(self.path, json.loads(self.rfile.read(taille)))

            self._traiter(action)

        def log_message(self, *args):
            pass

    class Serveur(ThreadingHTTPServer):
        # Sous Windows, True laisserait deux programmes partager le même port.
        allow_reuse_address = False

    return Serveur(("127.0.0.1", port), Requete)
