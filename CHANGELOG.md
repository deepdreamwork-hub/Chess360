# Historial de cambios

## [0.2.0] - 2026-12-12

### Añadido

- Consulta opcional de perfil y estadísticas públicas de Chess.com y Lichess.
- Descarga de historiales de ambas plataformas para rangos de fechas elegidos.
- Análisis según la zona horaria IANA del jugador y comparación de dos períodos.
- Interfaz organizada en pestañas, con ajustes avanzados, tableros, FEN y
  soluciones revelados bajo demanda.
- Métricas con volumen de partidas y filtros que explican qué resultados afectan.

### Corregido

- Las descargas de Lichess incluyen partidas clasificadas y casuales.
- Los fallos temporales de DNS se reintentan y se distinguen de un usuario
  inválido.
- Las descargas sin partidas en el rango seleccionado no dejan archivos PGN
  vacíos.

### Privacidad

- Los PGN se procesan localmente. Las consultas de perfil son opcionales y el
  país no se utiliza para inferir la zona horaria.
