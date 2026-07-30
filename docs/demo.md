# El bootstrap de demo y sus guardas

`scripts/demo.py` deja el proyecto listo para probar sin tener los PDFs ni
la cartera de su autor. El README cubre el uso normal; acá está el detalle
de por qué el script se niega a correr en algunas situaciones y cómo salir
de cada una.

## Por qué necesita guardas

El demo escribe en la **misma** colección de ChromaDB y la **misma** base
SQLite que usa la aplicación. No hay un entorno demo aparte, y es
deliberado: aislarlo dejaría los datos del demo invisibles para la API y la
interfaz, que es justamente lo que se quiere mostrar.

El precio de esa decisión es que, sobre una instalación con datos reales:

- **El paso 2 borra la cartera existente.** `insert_operaciones()` elimina
  todas las filas del usuario antes de insertar, y la aplicación es de un
  solo usuario: esa cartera es la tuya.
- **El paso 1 mezcla documentos.** Los PDFs sintéticos quedan indexados
  junto a los reales, y una respuesta puede combinar ambos.

## Qué pasa cuando hay datos

El script inspecciona antes de escribir y se detiene sin tocar nada:

```
⚠️  Se detectaron datos existentes — no se escribió nada
  • La cartera de user_id='demo' tiene 288 operaciones cargadas.
     El Paso 2 las BORRA para insertar el escenario demo.
  • La colección 'invertranca_course' ya tiene 1300 chunks de 86 documentos
     que no son fixtures.
     Reversible después con: python3 scripts/demo.py --cleanup

Si entendés el efecto y querés continuar:
  python3 scripts/demo.py --scenario mixta --force
```

El comando que sugiere reproduce los flags que hayas pasado, no solo el
escenario.

Un caso que también detiene la ejecución: si **no puede leer** la base para
saber si hay cartera. Un estado desconocido se trata como "hay datos", no
como "está vacía" — la causa más probable es que la aplicación esté
corriendo y tenga el archivo tomado.

## Con `--force`

Continúa, pero antes de la escritura destructiva hace un backup:

```
💾 Backup de la cartera actual: data/invertranca.db-backup-20260730-143022
   Para restaurarla:
     cp data/invertranca.db-backup-20260730-143022 data/invertranca.db
```

Detalles que importan:

- Usa la API de backup de SQLite, no una copia de archivo: la base corre en
  modo WAL y una copia plana puede perder transacciones del sidecar.
- El nombre conserva el del archivo original como prefijo para caer bajo la
  regla `data/invertranca.db-*` del `.gitignore`. Un backup con posiciones
  reales nunca debe poder commitearse.
- Nunca sobrescribe un backup anterior, aunque se corran dos en el mismo
  segundo.
- Si `SQLITE_PATH` apunta fuera de `data/`, avisa: ahí las reglas del
  `.gitignore` no llegan.

Si el backup falla, el script aborta sin insertar: sin red de contención no
sigue adelante.

## Revertir la ingesta

```bash
python3 scripts/demo.py --cleanup
```

Borra **solo** los chunks de los PDFs fixture, identificados por su
metadata `source`. Cualquier otro documento indexado queda intacto y la
cartera no se toca. Si falla a mitad de camino informa cuántos alcanzó a
borrar, en vez de dar a entender que no hizo nada.

## Escenarios de cartera

| Escenario | Qué muestra |
|---|---|
| `mixta` *(default)* | Bonos ARS concentrados + pierna en USD: dispara alerta de concentración y ejercita el camino multi-moneda |
| `bonos` | Concentración fuerte en bonos ARS (~93% en TX28/GD41/S17A6) |
| `cedears` | Sobreexposición a CEDEARs (~99% en AAPL/MSFT/NVDA/GOOGL/MELI) |

## Los fixtures

```
tests/fixtures/
├── pdfs/sample-curso.pdf                       # PDF sintético, 10 páginas
├── Cuenta_Corriente_Demo.xlsx                  # 3 escenarios de cartera
├── generate_sample_curso_pdf.py                # regenerador del PDF
└── generate_cuenta_corriente_demo_xlsx.py      # regenerador del Excel
```

Son 100% inventados, no derivados de ningún material real. Los dos
generadores son reutilizables: para cambiar o ampliar los fixtures se edita
el generador y se corre de nuevo, en lugar de tocar un binario a mano.
