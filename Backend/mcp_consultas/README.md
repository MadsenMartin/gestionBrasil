# Consultas desde Claude (MCP)

Un conector para preguntarle a Claude por los datos reales de Gestión Brasil desde
cualquier lado (celular, claude.ai, Claude Code). Es de sólo lectura.

    Claude ──HTTPS──> https://api.brasil.estudiotrivelloni.com.ar/mcp ──> Postgres (usuario `reportes`)

Es una URL más del backend: se despliega con él, no tiene servicio propio.

| Herramienta | Qué hace |
|---|---|
| `guia` | Qué hay en cada vista, signos, monedas y columnas (`guia.md` más las columnas reales) |
| `consultar_sql` | Un SELECT, en CSV. Trae 100 filas (2.000 como máximo) y corta a los 20 s |
| `saldos_cajas` | Plata en cada caja, en su moneda, hoy o a una fecha |
| `gastos` | Gastos en R$ y US$ por obra, proveedor, imputación, mes o unidad |
| `inversores` | Aportes, parte de los gastos y saldo de cada inversor por proyecto |
| `saldo_proveedores` | Facturado, pagado y lo que se debe |
| `buscar_movimientos` | Movimientos por palabras, obra, caja, tipo o fechas |
| `revisar_datos` | Fechas sin MEP, meses raros, gastos sin obra o rubro, posibles repetidos |

## Seguridad

- **Quién entra:** quien tenga `MCP_TOKEN`. Es una sola clave y muestra **todo lo que lee
  `reportes`, incluidas las cuentas de todos los inversores**. No compartirla.
- **Por qué no puede escribir ni ver otra cosa:** `reportes` sólo tiene SELECT sobre las vistas. Si alguna vez
  puede leer usuarios, sesiones o API keys, o escribir registros, el MCP deja de contestar.
- Para que Claude vea algo más, crear una vista y darle permiso: `GRANT SELECT ON mi_vista TO reportes`.
- Cada llamado queda en el log: `docker logs brasil_backend | grep MCP`.
- **Si se filtra la clave:** cambiar `MCP_TOKEN` en el `.env` y correr `docker compose up -d` en
  `/var/www/gestionBrAPI/Backend`. Vacía, lo apaga.

## Instalación (una vez)

1. En el `.env` del servidor:

       MCP_TOKEN=...              # python -c "import secrets; print(secrets.token_urlsafe(48))"
       REPORTES_DB_PASSWORD=...

   Con menos de 32 caracteres, el token no sirve y queda cerrado.
2. Desplegar el backend. No hay migraciones.
3. En claude.ai: Personalizar → Conectores → Agregar conector personalizado, con la URL de arriba, ingreso
   por "API key" enviada como `Authorization: Bearer`, y el token. En Claude Code:

       claude mcp add --transport http gestion-brasil https://api.brasil.estudiotrivelloni.com.ar/mcp --header "Authorization: Bearer <token>"

En una PC de desarrollo se usa SQLite: el protocolo responde, pero las consultas no.
