# Chess360

Chess360 analiza tu historial de partidas localmente y transforma resultados,
aperturas, tiempo, finales y errores en informes accionables.

![Chess360](https://placehold.co/1200x600/F8F6F1/0F172A?text=Chess360)

## Qué ofrece

- Resultados por color, ritmo y periodo.
- Evolución del Elo separada por modalidad.
- Rendimiento por apertura y ECO.
- Detección de finales reales y clasificación por material.
- Gestión del reloj, mapa horario y detector de tilt.
- Análisis opcional con Stockfish: ACPL, inaccuracies, mistakes, blunders y puntos de quiebre.
- Repertorio, desviaciones teóricas y posiciones problema.
- Plan de estudio y PGN editable de posiciones críticas.
- Exportación JSON/CSV y dashboard PNG.
- Aplicación Streamlit local con tableros SVG.

## Privacidad

Los PGN cargados se procesan en el equipo del usuario. Chess360 no usa una base
de datos remota ni publica partidas. Las descargas de Lichess o Chess.com son
opcionales y usan sus APIs públicas.

## Instalación

Requiere Python 3.11 o superior.

```bash
git clone https://github.com/deepdreamwork-hub/Chess360.git
cd Chess360
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Aplicación web local

```bash
streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Abre `http://localhost:8501`. El servidor solo escucha en localhost.

## Línea de comandos

```bash
python3 main.py partidas.pgn --usuario usuario --salida output
python3 main.py --usuario usuario --sitio lichess.com --salida output
python3 main.py --usuario usuario --sitio chess.com --salida output
python3 main.py partidas.pgn --usuario usuario --stockfish /usr/games/stockfish
```

## Stockfish

El análisis con motor es opcional. Instala Stockfish desde el gestor de paquetes
de tu distribución o indica la ruta al ejecutable con `--stockfish`.

## Desarrollo

```bash
pytest -q
```

Consulta [CONTRIBUTING.md](CONTRIBUTING.md) y [SECURITY.md](SECURITY.md).

## Licencia

Chess360 se publica bajo [GNU GPL v3](LICENSE).
