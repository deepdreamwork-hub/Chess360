# Historial de cambios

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
