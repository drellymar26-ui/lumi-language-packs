# LUMI language packs

Paquetes de diccionario offline para la app LUMI. Cada paquete es un **GitHub Release** con:

- `lexicon.sqlite`: la base de datos convertida para búsquedas offline;
- `LICENSE.txt`: la licencia original de la fuente, sin modificar;
- `ATTRIBUTION.md`: la atribución a los titulares de los derechos;
- `manifest.json`: idioma, versión, esquema, tamaño y SHA-256 de cada archivo, fuente y run que lo generó.

Los datos pertenecen a sus titulares y se distribuyen bajo sus licencias originales. LUMI no reclama su autoría, y su uso no implica respaldo de los titulares. La app solo instala paquetes cuyo SHA-256 figura en su lista de versiones aprobadas.

| Paquete | Fuente | Licencia |
|---|---|---|
| `en-us-wordnet-3.0` | Princeton WordNet 3.0 — Princeton University | [WordNet License](https://wordnet.princeton.edu/license-and-commercial-use) |
| `pl-pl-plwordnet-5.0` | plWordNet 5.0 — Politechnika Wrocławska / CLARIN-PL | [plWordNet License](https://clarin-pl.eu/license/plwordnet) |

Los paquetes se generan con *Actions → Publish language pack*, que descarga la fuente oficial, verifica su huella, convierte y publica. Un release existente nunca se sobrescribe.
