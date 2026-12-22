# Chess360

Chess360 analiza tu historial de partidas localmente y transforma resultados,
aperturas, tiempo, finales y errores en informes accionables.

![Chess360](https://placehold.co/1200x600/F8F6F1/0F172A?text=Chess360)

## Qué ofrece

- Resultados por color, ritmo y periodo; los ritmos usan el tiempo base más 40
  incrementos e incluyen la categoría clásica.
- Evolución del Elo separada por modalidad.
- Rendimiento por apertura y ECO.
- Detección de finales reales y clasificación por material.
- Gestión del reloj, mapa horario y detector de tilt.
- Estadísticas por día y hora según la zona horaria IANA elegida por el jugador.
- Comparación de resultados y variación de Elo entre dos períodos seleccionables.
- Consulta opcional de perfil y estadísticas públicas de Chess.com o Lichess.
- Descarga de historiales de ambas plataformas; en Lichess incluye partidas
  clasificadas y casuales.
- Análisis opcional con Stockfish: ACPL, inaccuracies, mistakes, blunders y puntos de quiebre.
- Repertorio, desviaciones teóricas y posiciones problema.
- Plan de estudio con tablero interactivo Chessground para arrastrar piezas y
  validar movimientos legales localmente; PGN editable de posiciones críticas.
- Exportación JSON/CSV y dashboard PNG.
- Aplicación Streamlit local con secciones independientes y tableros SVG;
  ajustes avanzados, FEN y soluciones se muestran bajo demanda.

## Privacidad

Los PGN cargados se procesan en el equipo del usuario. Chess360 no usa una base
de datos remota ni publica partidas. Las descargas de Lichess o Chess.com son
opcionales y usan sus APIs públicas.

Chessground y sus recursos visuales se incluyen localmente bajo GPL-3.0-or-later;
el tablero no carga JavaScript ni imágenes desde servicios externos.

La zona horaria se elige explícitamente en la aplicación; UTC y las zonas IANA
disponibles pueden seleccionarse. El país del perfil no se usa para inferirla.
La consulta de perfil y estadísticas también es opcional, y solo solicita datos
públicos; no envía el PGN a la plataforma. Los PGN sin hora exacta conservan su
fecha original, pero no se les asigna un día local ni se incluyen en períodos
fechados para evitar conversiones imprecisas.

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
python3 main.py partidas.pgn --usuario usuario --zona-horaria America/Mexico_City
python3 main.py --usuario usuario --sitio lichess.com --estadisticas-publicas
python3 main.py partidas.pgn --usuario usuario --db data/chess360.db
python3 main.py --desde-biblioteca --usuario usuario --db data/chess360.db
python3 main.py --db data/chess360.db --backup respaldo.db
python3 main.py --db data/chess360.db --restaurar respaldo.db
```

Los PGN analizados se agregan a la biblioteca local de forma incremental; las
partidas repetidas se omiten. La ruta predeterminada es `data/chess360.db` y se
puede cambiar con `CHESS360_DB_PATH` o con `--db`. Usa `--sin-guardar` para un
análisis puntual. En Streamlit, el origen **Biblioteca local** recupera partidas
entre sesiones; el apartado lateral permite descargar y restaurar respaldos `.db`.
Los nombres de usuario iguales en plataformas distintas permanecen como cuentas
separadas. La biblioteca local no se incluye en Git.

En la aplicación, selecciona la zona horaria antes de analizar. Con el informe
cargado, puedes elegir manualmente las fechas inicial y final de cada período
que quieras comparar. Para la CLI, la zona horaria predeterminada es UTC y se
puede cambiar con `--zona-horaria`. Los campos estadísticos disponibles dependen
de los datos que cada plataforma publica.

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
