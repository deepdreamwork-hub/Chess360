# Contribuir a Chess360

Gracias por querer mejorar Chess360.

## Desarrollo local

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Reglas

- Mantén los análisis sin depender de `print()` cuando sea posible.
- Añade pruebas para cambios de cálculo o formatos de PGN.
- No incluyas PGN personales, resultados, credenciales ni datos privados.
- Usa mensajes de commit breves y descriptivos.
- Ejecuta `pytest -q` antes de abrir una solicitud de cambios.

## Reportar problemas

Incluye el sistema operativo, versión de Python, comando ejecutado, mensaje
completo y, si corresponde, un PGN mínimo anonimizado que reproduzca el fallo.

