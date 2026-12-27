# DailyMealsApp

**DailyMealsApp** es una aplicación compartida para planificar el menú semanal, organizar la compra y consultar recetas mientras cocináis. La interfaz y la lógica de servidor usan **Python Flask**; Supabase continúa como proveedor de autenticación, PostgreSQL y Storage.

## Qué incluye esta base

- **Menú:** lista paginada o calendario semanal de lunes a domingo, identificado por los días de la semana y sin depender del día del mes. Muestra kcal y macronutrientes por plato y día, con el total semanal en el encabezado; cualquier miembro puede activar o dejar de usar menús.
- **Lista de la compra:** por defecto agrega los ingredientes de todos los menús activos del hogar; también permite generar una lista solo con los menús asignados al usuario. Indica en qué menús aparece cada ingrediente, estima el coste por paquetes completos y agrupa por supermercado.
- **Cocina:** muestra los platos de la semana activa; los ingredientes y pasos se solicitan al abrir cada receta.
- **Catálogos:** las secciones **Ingredientes** y **Platos** muestran tablas consultables y fichas con nutrición, precios, recetas y menús activos relacionados.
- **Hogares compartidos:** las cuentas del mismo hogar comparten menús, recetas y compras. La primera persona crea el hogar desde la app.
- **Administración:** solo las cuentas con rol `admin` en `household_members` ven el grid de tablas. Cada tabla tiene búsqueda al escribir y opciones para crear, editar o duplicar registros.
- **Imágenes:** el bucket es privado. Flask entrega URLs firmadas cuando las imágenes se acercan a la zona visible.
- **Seguridad:** las rutas Flask comprueban el rol consultado en la base de datos y RLS vuelve a comprobarlo al escribir. Los miembros pueden consultar y marcar productos comprados; las escrituras del catálogo y los menús son solo de administradores.

DailyMealsApp permite iniciar sesión, crear el primer hogar, cargar y consultar el catálogo, buscar registros en Administración, editarlos o duplicarlos, planificar menús, generar la compra y marcar productos. Al duplicar un plato también se copian sus ingredientes y pasos; al duplicar un menú se copian las comidas a las fechas de la nueva semana. La eliminación de registros se puede añadir después.

En la ficha de un registro puedes guardar cambios o **Guardar como nuevo**. Al duplicar un plato se copian también sus ingredientes y pasos; al duplicar un menú se copian sus comidas y se desplazan a las fechas de la nueva semana.

## Tecnologías

- Python 3.10 o posterior y Flask.
- Supabase Python SDK (`supabase-py`), Auth, Postgres y Storage.
- Plantillas Jinja, CSS y una pequeña mejora progresiva en JavaScript para lazy loading.

## Puesta en marcha

### 1. Preparar Supabase

1. Crea un proyecto Supabase.
2. En un proyecto nuevo, ejecuta [`supabase/schema.sql`](supabase/schema.sql) una sola vez desde **SQL Editor**. Incluye el esquema y las funciones actuales para los menús activos, invitaciones y compra compartida. Si la base de datos ya está configurada, no vuelvas a ejecutarlo.
   Para una base existente, aplica [`supabase/personal_menu_shopping.sql`](supabase/personal_menu_shopping.sql) para añadir propietarios a los menús y separar la lista personal de la lista del hogar. Después asigna propietario a los menús existentes desde Administración.
3. En **Authentication → Users**, crea las cuentas de las personas que usarán la app. Cada persona iniciará sesión con su propio correo y contraseña.
4. Copia la Project URL y la clave **publishable** (o la clave `anon` heredada) desde **Project Settings → API**.

### 2. Crear el entorno Python

En PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

En macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
```

Edita `.env` con los datos del proyecto:

```dotenv
SUPABASE_URL=https://tu-project-ref.supabase.co
SUPABASE_PUBLISHABLE_KEY=tu-clave-publishable
FLASK_SECRET_KEY=una-clave-aleatoria-larga
FLASK_DEBUG=false
FLASK_COOKIE_SECURE=false
FLASK_HOST=0.0.0.0
FLASK_PORT=5000
```

Puedes generar un secreto para Flask con:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

El `.env` está excluido de Git. **No uses una clave `service_role`**: DailyMealsApp usa la clave publishable junto al token de sesión de la persona autenticada, para que RLS continúe filtrando el acceso.

### 3. Arrancar Flask

```bash
python run.py
```

En el ordenador abre <http://127.0.0.1:5000>. Para entrar desde el móvil conectado a la misma Wi-Fi:

1. En Windows ejecuta `ipconfig` y busca la **Dirección IPv4** del adaptador Wi-Fi del ordenador, por ejemplo `192.168.1.25`.
2. En el móvil abre `http://192.168.1.25:5000`, sustituyendo la IP de ejemplo por la del ordenador.
3. Si Windows pregunta por el Firewall, permite Python en redes privadas. Si no pregunta y no conecta, permite el puerto TCP `5000` entrante únicamente en el perfil privado.

El servidor escucha en `0.0.0.0` para aceptar conexiones de la red local; no hace falta configurar redirección de puertos en el router. El modo debug está desactivado para ese acceso. En producción, utiliza un servidor WSGI y HTTPS; configura `FLASK_SECRET_KEY` estable y `FLASK_COOKIE_SECURE=true`.

Inicia sesión con una cuenta creada en Supabase y crea el hogar desde el formulario inicial. Quien lo crea obtiene el rol `admin` automáticamente.

Si tu cuenta ya pertenece al hogar, comprueba su rol en `household_members`. Un administrador del proyecto puede asignar el rol desde SQL Editor si fuera necesario:

```sql
update public.household_members
set role = 'admin'
where household_id = 'UUID-DEL-HOGAR'
  and user_id = 'UUID-DE-TU-CUENTA';
```

## Compartir el hogar

Cada cuenta puede pertenecer a un hogar en esta primera versión. Crea la cuenta desde **Authentication → Users** y comparte con esa persona el código que aparece en **Administración → Hogar**. En su primer acceso podrá introducirlo para unirse como miembro. Los miembros pueden consultar los datos y marcar productos comprados; solo los administradores pueden crear registros y gestionar membresías.

Al insertar datos manualmente desde Table Editor o SQL Editor, proporciona `household_id` explícitamente. Las inserciones autenticadas realizadas desde la app pueden usar el hogar de la sesión como valor predeterminado.

## Estructura

```text
.
├── mesa/
│   ├── __init__.py          # fábrica Flask, CSRF y filtros Jinja
│   ├── routes.py            # login, menú, compra, cocina y Storage
│   └── supabase_client.py   # clientes anon y autenticados por petición
├── static/
│   ├── css/app.css
│   └── js/app.js            # carga diferida de imágenes y recetas
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── household.html
│   ├── admin.html
│   ├── admin_edit.html
│   ├── forbidden.html
│   ├── menu.html
│   ├── shopping.html
│   ├── ingredients.html
│   ├── ingredient_detail.html
│   ├── dishes.html
│   ├── dish_detail.html
│   ├── kitchen.html
│   └── partials/recipe.html
├── supabase/
│   ├── schema.sql
│   └── personal_menu_shopping.sql
├── .env                     # configuración local; no se sube a Git
├── .env.example
├── requirements.txt
└── run.py
```

## Modelo de datos

| Tabla | Para qué sirve |
| --- | --- |
| `households` | Hogar compartido que agrupa la planificación. |
| `household_members` | Cuentas del hogar y su rol (`admin` o `member`). |
| `household_invites` | Código privado para que una cuenta nueva se una al hogar; solo lo consultan administradores. |
| `supermarkets` | Tiendas y ruta privada de sus logos. |
| `ingredients` | Unidad base, precio y paquete, supermercado preferido, nutrición por 100 g, peso por unidad, valoración e imagen. Su ficha muestra los platos que lo utilizan. |
| `dishes` | Platos activos/inactivos, raciones de referencia, tiempos y portada. Su ficha muestra ingredientes y menús activos. |
| `recipe_ingredients` | Cantidad de cada ingrediente para las raciones de referencia. |
| `recipe_steps` | Pasos ordenados, duración opcional e imagen. |
| `weekly_menus` | Menús semanales con propietario opcional; puede haber varios activos por hogar y empiezan en lunes. |
| `menu_entries` | Plato, día, tipo de comida y raciones planificadas. |
| `shopping_lists` | Lista del hogar o lista personal del usuario, asociada al menú semanal. |
| `shopping_list_items` | Ingredientes agregados, supermercado y estado comprado. |

## Orden recomendado para los primeros registros

Empieza con un solo plato completo y comprueba el flujo antes de cargar todo tu catálogo. Abre **Administración** desde la cuenta con rol `admin` y sigue este orden:

1. **Supermercados** (opcional, pero conviene crearlos primero). Así podrás asignar una tienda al guardar cada ingrediente.
2. **Ingredientes.** Define su unidad base (`g`, `ml` o `ud`), paquete, precio y supermercado. La nutrición y la valoración pueden añadirse ahora o dejarse vacías para completarlas después.
3. **Platos.** Crea el título y las raciones de referencia. Deja marcado **Activo** para que aparezca en el menú.
4. **Ingredientes de la receta.** Selecciona un plato y sus ingredientes, uno por uno. Cada cantidad debe estar expresada en la unidad base del ingrediente y corresponder a las raciones de referencia del plato.
5. **Pasos de preparación.** Añádelos en orden, empezando por la posición 1.
6. **Menú semanal.** Crea el menú con fecha de inicio en lunes, asigna el usuario propietario si quieres que aparezca en su filtro personal y déjalo en planificación mientras lo completas.
7. **Comidas del menú.** Asigna platos a días de esa semana, elige desayuno/snack/almuerzo/cena/otros e indica las raciones planificadas.
8. **Activa el menú.** Cuando esté listo, cambia su estado a `active`. El hogar puede mantener varios menús activos; la vista del menú combina los activos de la semana más reciente.
9. **Comprueba el resultado.** Mira **Menú** en lista y calendario para consultar macros por plato, día y semana y abre **Cocina** para revisar ingredientes y pasos. En **Lista de la compra**, pulsa **Generar lista**; se agregan los ingredientes de todos los menús activos del hogar y se agrupan por supermercado.

Por ejemplo, para probar una tortilla: crea el supermercado si lo necesitas; registra patata en `g`, huevo en `ud` y aceite en `ml`; crea el plato para 2 raciones; añade cantidades a la receta y dos pasos; ponlo en un menú semanal y genera la compra. Si algo no aparece, confirma que el plato y los ingredientes estén activos y que las relaciones estén seleccionadas en los formularios.

Los UUID y `household_id` se gestionan automáticamente en los formularios; no hace falta copiarlos para estas operaciones. Usa **Artículo manual de compra** solo para productos que no pertenezcan a ninguna receta.

### Unidades y lista de la compra

- `ingredients.base_unit` admite `g`, `ml` o `ud`; usa esa misma unidad para la cantidad de receta.
- Las cantidades de `recipe_ingredients` corresponden a `dishes.default_servings`. La lista se escala según las raciones de cada entrada del menú.
- `ingredients.price` corresponde al paquete definido por `package_quantity` y `package_unit`; para paquetes `pack`, `package_quantity` indica cuántas unidades base contiene. `preferred_supermarket_id` indica dónde comprarlo. La estimación redondea al siguiente paquete completo. Configura `PRICE_CURRENCY` en `.env` con el código que corresponda a tus precios (por defecto `AUD`, igual que los datos de ejemplo).
- Se guardan calorías, proteínas, grasas y carbohidratos por 100 g (por 100 ml cuando la unidad base es ml), además de una valoración de 0 a 10. En ingredientes por unidad (`ud`), indica el peso aproximado por unidad para incluirlos en los cálculos nutricionales y convertir el precio cuando el paquete se define por unidades.
- **Generar lista** permite elegir entre todos los menús activos del hogar o solo los menús cuyo propietario sea la cuenta actual. Los menús existentes sin propietario deben asignarse desde Administración para que aparezcan en la lista personal.
- `generate_shopping_list` conserva por separado la lista compartida y la lista personal, suma ingredientes repetidos dentro del ámbito elegido y conserva las marcas de compra. Los artículos manuales no tienen coste estimable automáticamente.

## Cargar el menú de ejemplo

El archivo [`supabase/sample_data.sql`](supabase/sample_data.sql) añade cuatro supermercados (Aldi, Woolworths, Foodland y Coles), ingredientes con precios y macros estimados, recetas rápidas y una semana de ejemplo para una persona. Los precios son aproximados en AUD y el menú es alto en proteína, saciante y de carbohidratos moderados; no es una dieta keto estricta.

Para ejecutarlo:

1. Copia el UUID de tu hogar desde `households`.
2. Abre `supabase/sample_data.sql` y sustituye el UUID cero de `v_household_id` por el tuyo.
3. Ejecuta el archivo en **Supabase → SQL Editor**. Si ya hay otro menú activo o un menú distinto para esa semana, el script se detiene para evitar sobrescribirlo.
4. Actualiza DailyMealsApp y pulsa **Generar lista** en la sección de compra.

Puedes cambiar ingredientes, cantidades o precios en el archivo antes de ejecutarlo. Repetirlo dentro de la misma semana actualiza los registros de ejemplo sin duplicar comidas.

## Cargar una ampliación vegetariana

El archivo [`supabase/vegetarian_expansion.sql`](supabase/vegetarian_expansion.sql) amplía el catálogo con tofu, edamame, arroz, pasta integral, legumbres, zanahoria, cebolla y pimientos, además de desayunos de leche con avena y proteína. También prepara recetas y un menú semanal vegetariano completo. Incluye lácteos y huevos, por lo que es vegetariano, no vegano; las cantidades son para una persona y los precios AUD son estimaciones.

Antes de ejecutarlo, sustituye el UUID cero de `v_household_id` por el UUID de tu hogar y ejecútalo en **Supabase → SQL Editor**. El script evita duplicar el menú de ejemplo si se vuelve a ejecutar. Si ya hay otro menú activo, deja el vegetariano en planificación; archiva el menú activo desde Administración y activa el vegetariano cuando quieras usarlo. Después puedes generar su lista de compra desde la app.

## Imágenes y límites de Storage

El esquema crea `recipe-media` como bucket privado, con un máximo de 5 MiB por archivo y tipos JPEG, PNG, WebP y AVIF. Los objetos usan rutas como:

```text
<household-uuid>/ingredients/<image-id>.webp
<household-uuid>/dishes/<image-id>.webp
<household-uuid>/steps/<image-id>.webp
<household-uuid>/supermarkets/<image-id>.webp
```

El panel no envía archivos directamente: primero súbelos desde **Supabase → Storage → recipe-media**, dentro de una de las carpetas anteriores, y pega la ruta relativa en el campo de imagen del formulario de administración de DailyMealsApp. Por ejemplo, para un plato: `UUID-DEL-HOGAR/dishes/tortilla.webp`. El campo puede quedar vacío; la app mostrará un marcador genérico. RLS permite escribir imágenes solo a administradores del hogar.

Flask firma las rutas con la sesión del usuario y devuelve URLs de cinco minutos. Las listas están paginadas; solo las imágenes visibles se solicitan y los pasos se cargan al abrir una receta. Conviene redimensionar y comprimir las fotos a WebP/AVIF. RLS bloquea a cuentas ajenas al hogar, pero no limita las descargas repetidas de sus miembros; las cuotas de transferencia dependen del proyecto Supabase.

El esquema guarda rutas de objetos, no URLs públicas, para facilitar una migración posterior a un almacenamiento compatible con S3 o a tu VPS.

## Próximas mejoras priorizadas

1. Edición y eliminación de ingredientes, supermercados, platos, recetas y menús desde el panel.
2. Invitaciones al hogar por correo, sin copiar UUID manualmente.
3. Resumen nutricional estimado por ración y día.
4. Presupuesto semanal y comparación de precios entre tiendas.
5. Copiar semanas, repetir platos y mover comidas.
6. Compresión y miniaturas de imágenes antes de subirlas.
7. Lista móvil con cambios tolerantes a cortes de conexión.
8. Despensa para descontar lo que ya hay en casa.
