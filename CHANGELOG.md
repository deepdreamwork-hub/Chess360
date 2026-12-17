# Historial de cambios

## [0.4.0] - 2026-12-17

### Añadido

- Posiciones de ejercicios de Stockfish con el FEN previo al error y una
  jugada sugerida legal.
- Consulta opcional de perfiles y estadísticas públicas de Chess.com y
  Lichess, y descarga de historiales de ambas plataformas, incluidas partidas
  clasificadas y casuales de Lichess.
- Comparación del rendimiento entre dos períodos y estadísticas por día y hora
  según la zona horaria IANA elegida por el jugador.
- Corpus de prueba reproducible en `tests/fixtures/`.

### Mejorado

- El tablero Chessground adopta la orientación del turno inicial del ejercicio
  y la conserva al jugar.
- Las desviaciones de apertura se ubican según si se desvió el jugador o su
  rival, y solo se señalan cuando existe una línea conocida.
- La clasificación de ritmos estima el tiempo con la fórmula base + 40 ×
  incremento, incluye la categoría clásica y corrige controles rápidos y por
  bloques.
- Los filtros se aplican desde el núcleo sin perder el repertorio, y los
  nombres de aperturas obtenidos de URLs ECO de Chess.com se limpian y agrupan.
- Las fases de juego se detectan conjuntamente por material y jugada; las
  evaluaciones extremas y de mate de Stockfish quedan acotadas.
- Las métricas de perfil de estilo muestran denominadores claros y resultados
  descriptivos, y `merge_reports` reúne el informe completo.

### Corregido

- La interfaz maneja con seguridad una selección que mezcla problemas con y sin
  solución de motor.
- Los Elo ausentes se conservan como `None`, no como `0.0`; tilt y rachas
  respetan el orden cronológico.
- Se corrigieron el cálculo de `conversion_final_pct` y el registro de errores
  internos de cada partida PGN.
- Las descargas de Chess.com no generan archivos vacíos, conservan lo ya
  descargado ante interrupciones y reintentan fallos transitorios.
- Bug en análisis de jaque mate, las jugadas hechas por el usuario que resultaron en mate ya no aparecen como error.

## [0.3.0] - 2026-12-14

### Añadido

- Tableros interactivos Chessground en posiciones de estudio y problemas, con
  movimientos legales validados localmente.

### Mejorado

- Gráfico de aperturas con barras apiladas por victorias, derrotas y tablas,
  cantidades de partidas en el eje y resultados W/L/D al final de cada barra.
- Tablero de estudio con el tema visual elegido, tamaño adaptable y controles
  para reiniciar la posición.

### Corregido

- Al reiniciar una posición se limpian también los indicadores de la última
  jugada.

### Privacidad

- Chessground y sus recursos se sirven desde el paquete local, sin cargar
  recursos del tablero desde servicios externos.

## [Unreleased]

### Añadido

- Consulta opcional de perfiles y estadísticas públicas de Chess.com y Lichess.
- Descarga de historiales de ambas plataformas para rangos de fechas elegidos.
- Comparación del rendimiento entre dos períodos seleccionables.
- Estadísticas por día de la semana y hora, ajustadas a la zona horaria IANA
  elegida por el jugador.
- Interfaz organizada en secciones, con opciones avanzadas, FEN y soluciones
  disponibles bajo demanda.
- Métricas con volumen de partidas y filtros que indican qué resultados afectan.

### Corregido

- Las descargas de Lichess incluyen partidas clasificadas y casuales.
- Los fallos temporales de DNS se reintentan y se distinguen de un usuario
  inválido.
- Las descargas sin partidas en el rango seleccionado no dejan archivos PGN
  vacíos.

### Privacidad

- Los PGN se procesan localmente; las consultas de perfil y las descargas son
  opcionales.
- El país del perfil no se usa para inferir la zona horaria.
