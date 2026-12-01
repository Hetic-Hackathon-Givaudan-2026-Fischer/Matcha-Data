"""API Data (FastAPI) : `flavortrends serve`, puis http://localhost:8000/docs.

Couches (comme hackathon-app) :
- core/          réglages, erreurs métier, vocabulaire du contrat ;
- schemas/       contrat v2 (Pydantic), un fichier par domaine ;
- repositories/  fichiers publiés, identifiants, moteur de prévision, LLM local ;
- services/      logique et traduction interne → contrat ; ne dépend que des Protocols de services/ports.py ;
- v2/            router, deps (seul endroit qui câble les implémentations), endpoints minces.
Les modules de calcul (outlook, analyst, assistant, spike2) restent hors de ce package.
"""
from .main import app

__all__ = ["app"]
