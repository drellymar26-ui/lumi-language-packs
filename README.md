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
| `es-es-mcr-omw-2.0` | Spanish WordNet / MCR 3.0 vía Open Multilingual Wordnet 2.0 — Universitat Politècnica de Catalunya | CC BY 3.0 |
| `it-it-multiwordnet-omw-2.0` | MultiWordNet vía OMW 2.0 — Fondazione Bruno Kessler | CC BY 3.0 |
| `fr-fr-wolf-omw-2.0` | WOLF vía OMW 2.0 — Inria | CeCILL-C |
| `zh-cn-cow-omw-2.0` | Chinese Open Wordnet vía OMW 2.0 — F. Bond y S. Wang | licencia tipo WordNet (ver LICENSE.txt) |
| `ja-jp-jwn-omw-2.0` | Japanese Wordnet vía OMW 2.0 — NICT | licencia tipo WordNet (ver LICENSE.txt) |
| `de-de-odenet-1.4` | OdeNet 1.4 — Darmstadt University of Applied Sciences | CC BY-SA 4.0 |
| `pl-pl-polimorf-2018.07.22` | PoliMorf 2018-07-22 (Polish grammar, subset) — IPI PAN | BSD 2-Clause |

Los paquetes se generan con *Actions → Publish language pack*, que descarga la fuente oficial, verifica su huella, convierte y publica. Un release existente nunca se sobrescribe.

**Aviso sobre definiciones:** fr-FR y zh-CN no traen definiciones propias, y es-ES e it-IT traen pocas (ver `manifest.json` y `conversion.json`). Estos paquetes dan lema, categoría, sinónimos y enlace de synset (ILI); la app lo indica al usuario.
