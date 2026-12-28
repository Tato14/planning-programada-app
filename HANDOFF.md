# Desplegament

## Amb dades reals: equip o servidor de l'IDI

```bash
docker build -t programada .
docker run -p 8501:8501 -e APP_PASSWORD=... -e ENTORN_INTERN=1 programada
```

- `APP_PASSWORD` activa la contrasenya d'entrada. No substitueix l'autenticació corporativa: en un servidor compartit, l'app ha d'anar darrere seu.
- `ENTORN_INTERN=1` amaga l'avís de no pujar-hi dades reals.
- En un portàtil amb Windows: doble clic a `executar.bat`. Busca el Python que hi hagi (de la 3.10 a la 3.13, també Miniconda). La primera vegada instal·la els paquets (uns minuts) a la carpeta local de l'usuari, fora de l'OneDrive, i després obre l'app al navegador. Només escolta en aquell ordinador.
- En qualsevol altre equip: `pip install -r requirements.txt` i `streamlit run streamlit_app.py`.

L'app no desa res al disc: els fitxers viuen a la memòria de la sessió.

## Demostració: Streamlit Community Cloud

1. https://share.streamlit.io › New app › branca `main`, fitxer `streamlit_app.py`, Python 3.11.
2. Settings › Secrets: `APP_PASSWORD = "..."`.
3. Es redesplega sola amb cada canvi a `main`.

És un servei extern: només dades fictícies.

## Comprovar que funciona

"Carregar la demo" › setmana 04/01-10/01/2027 › Proposar l'assignació. Han de sortir 456 estudis, tots assignats, i cap incompliment. Les quatre setmanes de gener: 1.789 estudis, 1.783 assignats i 6 pendents (una RM de mama que ningú del quadre fa).

Cada setmana triga entre 3 i 15 segons, segons l'ordinador.

## Abans de pujar res al repositori

```bash
python -m pytest -q
git ls-files -co --exclude-standard | grep -iE '\.(xlsx|csv|eml|zip)$'   # només plantilles/ i demo/DEMO_*
```
