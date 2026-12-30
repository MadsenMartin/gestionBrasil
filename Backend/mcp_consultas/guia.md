# Datos de Gestión Brasil

Base PostgreSQL de Conceptual (obras en Brasil), en producción. Se leen **vistas**, no
tablas. Los nombres llevan mayúsculas, espacios y acentos: van entre comillas dobles,
ej. `SELECT "Fecha Reg" FROM db_total`.

## Qué hay en cada vista

- `db_total`: todos los movimientos de tesorería activos, uno por fila. Es la base de casi todo.
- `cuenta_corriente_inversores`: lo que aportó cada inversor en cada proyecto y su parte de los
  gastos, con los indirectos ya repartidos. **Cada gasto se repite una vez por inversor**: para el
  gasto de una obra usar `db_total`, nunca sumar acá sin filtrar un inversor.
- `db_presupuestos_ss` y `db_presupuestos`: presupuestos de contratistas, con saldo. Están vacías mientras
  no se cargue ninguno.
- `proyectos`, `imputaciones`, `unidades_de_negocio`, `lista_proveedores_cajas`: los catálogos.

Las facturas en sí (chave de acesso, archivo, si está impaga) no están en las vistas.

## Moneda: lo que más confunde

- Los importes están en **R$**, también cuando `"Moneda"` dice `U$D`. **La excepción** es
  `"Moneda" = 'U$D' AND "Tipo de cambio" = 1`: ese importe está en dólares. Sumar todo junto mezcla monedas.
- A dólares, en este orden: tipo de cambio 1 y moneda U$D, el importe tal cual; tipo de cambio propio
  distinto de 1, se divide por él; si no, se divide por `"Tipo de cambio MEP"`.
- `"Total Gasto/Ingreso USD"` y `"Monto OP/REC USD"` de `db_total` no contemplan la excepción:

      CASE WHEN "Moneda" = 'U$D' AND "Tipo de cambio" = 1 THEN x
           WHEN "Tipo de cambio" <> 1 THEN x / "Tipo de cambio"
           ELSE x / "Tipo de cambio MEP" END

- Si falta el MEP de una fecha, el importe en dólares es NULL y `sum` lo saltea sin avisar. Las herramientas lo informan.
- Algunas columnas de `cuenta_corriente_inversores` dicen AR$ o "25%": son nombres heredados. Son R$, y el
  porcentaje es el de cada inversor.

## Signos y tipos de registro

Lo que sale es **negativo**. `"Total Gasto/Ingreso"` es lo devengado; `"Monto OP/REC"` es lo que se movió en la caja.

| Tipo | Qué es | Gasto/Ingreso | OP/REC |
|---|---|---|---|
| FC | Factura de compra | sí | no |
| OP | Pago de una factura | no | sí |
| RETH | Retención hecha al pagar | no | sí |
| PSF | Pago sin factura | sí | sí |
| ISF | Ingreso sin factura, sobre todo aportes de socios | sí | sí |
| MC | Movimiento entre cajas: un registro por caja | no | sí |

- **Gasto** = FC + PSF. Sumar también OP cuenta dos veces lo mismo.
- **Saldo de caja** = suma de `"Monto OP/REC"`. La caja "Facturas" es técnica y da 0.
- El período es `"Mes imputación"` (AAAAMM). La fecha del movimiento es `"Fecha Reg"`.
- `"Contrapartida"` es el proveedor, o la otra caja en los MC.

## Cómo contestar

- Primero la herramienta armada; SQL para lo que no cubre.
- El número primero, con moneda y período. Decir qué quedó afuera si la herramienta lo avisa.
- Los totales se suman en el SQL, no a mano sobre filas.
