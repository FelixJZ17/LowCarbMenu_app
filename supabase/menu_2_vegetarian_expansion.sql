-- DailyMealsApp — ampliación vegetariana con precios estimados en AUD.
-- Incluye desayuno de leche + avena + proteína, snacks proteicos, ensaladas,
-- tofu, arroz, pasta integral, zanahoria, cebolla y pimiento.
-- Orientación: una persona, vegetariana (incluye lácteos y huevos), alta en
-- proteína y saciante; no es una dieta keto estricta.
--
-- ANTES DE EJECUTAR: sustituye el UUID cero por el id de tu hogar de
-- public.households. Ejecuta este archivo después de schema.sql.
-- Si ya hay otro menú activo, el menú vegetariano se crea en planificación
-- para no reemplazarlo. Si no hay menú activo, el vegetariano queda activo.

do $$
declare
  v_household_id uuid := '00000000-0000-0000-0000-000000000000'; -- REEMPLAZAR
  v_owner_user_id uuid;
  v_week_start date;
  v_menu_id uuid;
  v_menu_status text;
  v_menu_title constant text := 'Menú vegetariano de ejemplo';
begin
  if v_household_id = '00000000-0000-0000-0000-000000000000'::uuid then
    raise exception 'Edita v_household_id con el UUID real de tu hogar antes de ejecutar este ejemplo.';
  end if;

  if not exists (select 1 from public.households where id = v_household_id) then
    raise exception 'No existe el hogar indicado en v_household_id.';
  end if;

  select created_by into v_owner_user_id
    from public.households
   where id = v_household_id;

  -- Si el menú vegetariano ya existe, reutiliza su semana para evitar duplicarlo.
  select id, week_start_date
    into v_menu_id, v_week_start
    from public.weekly_menus
   where household_id = v_household_id
     and title = v_menu_title
     and week_start_date >= date_trunc('week', current_date)::date
   order by week_start_date desc
   limit 1;

  -- Si es la primera carga, usa la semana posterior a la última planificada.
  if v_week_start is null then
    select greatest(
      coalesce(max(week_start_date) + 7, date_trunc('week', current_date + interval '7 days')::date),
      date_trunc('week', current_date + interval '7 days')::date
    )
      into v_week_start
      from public.weekly_menus
     where household_id = v_household_id;
  end if;

  select case when exists (
    select 1
      from public.weekly_menus
     where household_id = v_household_id
       and status = 'active'
       and id is distinct from v_menu_id
  ) then 'planning' else 'active' end
    into v_menu_status;

  -- Supermercados pedidos. No crea una segunda fila si ya existe, por ejemplo, "ALDI".
  insert into public.supermarkets (household_id, name, website_url, is_active)
  select v_household_id, seed.name, seed.website_url, true
    from (values
      ('Aldi', 'https://www.aldi.com.au/'),
      ('Woolworths', 'https://www.woolworths.com.au/'),
      ('Foodland', 'https://www.foodlandsa.com.au/'),
      ('Coles', 'https://www.coles.com.au/')
    ) as seed(name, website_url)
   where not exists (
     select 1 from public.supermarkets as current_store
      where current_store.household_id = v_household_id
        and lower(current_store.name) = lower(seed.name)
   )
  on conflict (household_id, name) do update
    set website_url = excluded.website_url,
        is_active = true,
        updated_at = now();

  update public.supermarkets as current_store
     set website_url = seed.website_url,
         is_active = true,
         updated_at = now()
    from (values
      ('Aldi', 'https://www.aldi.com.au/'),
      ('Woolworths', 'https://www.woolworths.com.au/'),
      ('Foodland', 'https://www.foodlandsa.com.au/'),
      ('Coles', 'https://www.coles.com.au/')
    ) as seed(name, website_url)
   where current_store.household_id = v_household_id
     and lower(current_store.name) = lower(seed.name);

  -- Macros aproximados por 100 g; los precios son del paquete descrito.
  insert into public.ingredients (
    household_id, name, category, notes, base_unit,
    calories_per_100g, protein_per_100g, fat_per_100g, carbohydrates_per_100g,
    rating, price, package_quantity, package_unit, preferred_supermarket_id, is_active
  )
  select
    v_household_id,
    seed.name,
    seed.category,
    seed.notes,
    seed.base_unit,
    seed.calories,
    seed.protein,
    seed.fat,
    seed.carbohydrates,
    seed.rating,
    seed.price_aud,
    seed.package_quantity,
    seed.package_unit,
    store.id,
    true
  from (values
    ('Leche semidesnatada', 'Lácteos', null::text, 'ml', 47.0, 3.5, 1.5, 4.8, 8.0, 4.50, 2.0, 'l', 'Woolworths'),
    ('Avena tradicional', 'Cereales', null::text, 'g', 389.0, 16.9, 6.9, 66.3, 9.0, 3.20, 1000.0, 'g', 'Aldi'),
    ('Plátano', 'Fruta', null::text, 'g', 89.0, 1.1, 0.3, 22.8, 8.5, 4.50, 1000.0, 'g', 'Coles'),
    ('Cacao puro sin azúcar', 'Despensa', null::text, 'g', 228.0, 19.6, 13.7, 57.9, 8.0, 5.00, 250.0, 'g', 'Aldi'),
    ('Tofu firme', 'Proteína vegetal', null::text, 'g', 144.0, 17.3, 8.7, 2.8, 9.5, 4.50, 450.0, 'g', 'Aldi'),
    ('Edamame congelado', 'Proteína vegetal', null::text, 'g', 121.0, 12.0, 5.2, 8.9, 9.0, 5.50, 500.0, 'g', 'Woolworths'),
    ('Arroz integral microondas', 'Cereales preparados', null::text, 'g', 151.0, 3.5, 1.2, 31.5, 8.5, 2.20, 250.0, 'g', 'Aldi'),
    ('Pasta integral', 'Cereales', 'Peso en seco para las recetas.', 'g', 350.0, 13.0, 2.5, 70.0, 8.5, 3.50, 500.0, 'g', 'Coles'),
    ('Pimentón ahumado', 'Especias', null::text, 'g', 282.0, 14.0, 13.0, 54.0, 8.0, 2.80, 40.0, 'g', 'Foodland'),
    ('Lentejas en conserva escurridas', 'Conservas', null::text, 'g', 116.0, 9.0, 0.4, 20.0, 9.0, 1.30, 400.0, 'g', 'Foodland'),
    ('Alubias negras en conserva escurridas', 'Conservas', null::text, 'g', 132.0, 8.9, 0.5, 23.7, 8.5, 1.30, 400.0, 'g', 'Coles'),
    ('Passata de tomate', 'Conservas', null::text, 'g', 30.0, 1.5, 0.2, 5.5, 8.5, 2.50, 700.0, 'g', 'Woolworths'),
    ('Cebolla', 'Verdura', null::text, 'g', 40.0, 1.1, 0.1, 9.3, 8.5, 2.80, 1000.0, 'g', 'Foodland'),
    ('Zanahoria', 'Verdura', null::text, 'g', 41.0, 0.9, 0.2, 9.6, 8.5, 2.50, 1000.0, 'g', 'Coles'),
    ('Pimiento rojo', 'Verdura', null::text, 'g', 31.0, 1.0, 0.3, 6.0, 9.0, 2.20, 1.0, 'ud', 'Woolworths'),
    ('Pimiento verde', 'Verdura', null::text, 'g', 20.0, 0.9, 0.2, 4.6, 8.5, 1.80, 1.0, 'ud', 'Aldi'),
    ('Champiñones', 'Verdura', null::text, 'g', 22.0, 3.1, 0.3, 3.3, 8.5, 3.50, 250.0, 'g', 'Aldi'),
    ('Calabacín', 'Verdura', null::text, 'g', 17.0, 1.2, 0.3, 3.1, 8.5, 2.00, 1.0, 'ud', 'Foodland'),
    ('Mozzarella vegetariana rallada', 'Lácteos', 'Comprueba que el cuajo sea apto para vegetarianos.', 'g', 280.0, 28.0, 17.0, 3.0, 8.0, 5.00, 250.0, 'g', 'Coles'),
    ('Salsa de soja reducida en sal', 'Despensa', null::text, 'ml', 53.0, 8.0, 0.6, 5.0, 8.0, 3.50, 250.0, 'ml', 'Woolworths'),
    ('Soja texturizada', 'Proteína vegetal', 'Peso en seco; hidratar antes de cocinar.', 'g', 330.0, 50.0, 1.0, 33.0, 8.5, 5.00, 250.0, 'g', 'Foodland'),
    ('Yogur griego alto en proteína', 'Lácteos', null::text, 'g', 59.0, 10.0, 0.4, 3.6, 9.0, 6.50, 1000.0, 'g', 'Aldi'),
    ('Semillas de chía', 'Semillas', null::text, 'g', 486.0, 16.5, 30.7, 42.1, 8.5, 4.50, 200.0, 'g', 'Aldi'),
    ('Frutos rojos congelados', 'Fruta', null::text, 'g', 50.0, 1.0, 0.5, 12.0, 8.5, 5.50, 500.0, 'g', 'Aldi'),
    ('Proteína whey', 'Suplementos vegetarianos', 'Opcional en los desayunos.', 'g', 400.0, 80.0, 6.0, 8.0, 7.5, 25.00, 500.0, 'g', 'Woolworths'),
    ('Huevo', 'Lácteos y huevos', 'Datos por 100 g de parte comestible.', 'ud', 143.0, 13.0, 9.5, 0.7, 9.5, 6.00, 12.0, 'ud', 'Foodland'),
    ('Queso cottage', 'Lácteos', null::text, 'g', 92.0, 12.0, 3.0, 3.8, 9.0, 5.50, 500.0, 'g', 'Coles'),
    ('Garbanzos en conserva escurridos', 'Conservas', null::text, 'g', 164.0, 8.9, 2.6, 27.4, 8.0, 1.20, 400.0, 'g', 'Foodland'),
    ('Alubias rojas en conserva escurridas', 'Conservas', null::text, 'g', 127.0, 8.7, 0.5, 22.8, 8.0, 1.20, 400.0, 'g', 'Aldi'),
    ('Tomate triturado en lata', 'Conservas', null::text, 'g', 24.0, 1.2, 0.2, 4.2, 8.5, 1.20, 400.0, 'g', 'Foodland'),
    ('Espinaca baby lista', 'Verdura preparada', null::text, 'g', 23.0, 2.9, 0.4, 3.6, 9.0, 2.50, 120.0, 'g', 'Foodland'),
    ('Hojas de ensalada listas', 'Verdura preparada', null::text, 'g', 20.0, 2.0, 0.3, 3.5, 8.5, 3.50, 120.0, 'g', 'Aldi'),
    ('Tomate cherry', 'Verdura', null::text, 'g', 18.0, 0.9, 0.2, 3.9, 8.5, 3.50, 250.0, 'g', 'Coles'),
    ('Pepino', 'Verdura', null::text, 'g', 15.0, 0.7, 0.1, 3.6, 8.5, 2.00, 1.0, 'ud', 'Coles'),
    ('Aceite de oliva', 'Despensa', null::text, 'ml', 884.0, 0.0, 100.0, 0.0, 8.5, 12.00, 1.0, 'l', 'Coles'),
    ('Limón', 'Fruta', null::text, 'ud', 29.0, 1.1, 0.3, 9.3, 8.0, 1.20, 1.0, 'ud', 'Woolworths'),
    ('Aguacate', 'Fruta', null::text, 'g', 160.0, 2.0, 14.7, 8.5, 8.5, 2.50, 1.0, 'ud', 'Foodland'),
    ('Brócoli congelado', 'Verdura preparada', null::text, 'g', 34.0, 2.8, 0.4, 7.0, 8.5, 3.50, 500.0, 'g', 'Aldi'),
    ('Patata baby', 'Verdura', 'Opcional; reduce o elimina para bajar carbohidratos.', 'g', 77.0, 2.0, 0.1, 17.0, 8.0, 4.50, 1000.0, 'g', 'Aldi')
  ) as seed(name, category, notes, base_unit, calories, protein, fat, carbohydrates, rating, price_aud, package_quantity, package_unit, supermarket_name)
  join lateral (
    select candidate.id
      from public.supermarkets as candidate
     where candidate.household_id = v_household_id
       and lower(candidate.name) = lower(seed.supermarket_name)
     order by (candidate.name = seed.supermarket_name) desc, candidate.created_at
     limit 1
  ) as store on true
  on conflict (household_id, name) do update set
    category = excluded.category,
    notes = excluded.notes,
    base_unit = excluded.base_unit,
    calories_per_100g = excluded.calories_per_100g,
    protein_per_100g = excluded.protein_per_100g,
    fat_per_100g = excluded.fat_per_100g,
    carbohydrates_per_100g = excluded.carbohydrates_per_100g,
    rating = excluded.rating,
    price = excluded.price,
    package_quantity = excluded.package_quantity,
    package_unit = excluded.package_unit,
    preferred_supermarket_id = excluded.preferred_supermarket_id,
    is_active = true,
    updated_at = now();

  insert into public.dishes (
    household_id, title, summary, default_servings,
    preparation_minutes, cooking_minutes, is_active
  )
  values
    (v_household_id, 'Bol de leche con avena, proteína y plátano', 'Desayuno rápido con leche, avena y proteína en polvo.', 1, 4, 0, true),
    (v_household_id, 'Avena nocturna de leche, cacao y proteína', 'Se prepara la noche anterior y se come fría.', 1, 5, 0, true),
    (v_household_id, 'Bol de leche con avena, proteína y frutos rojos', 'Otra combinación sencilla para desayunar.', 1, 4, 0, true),
    (v_household_id, 'Tofu revuelto con espinaca y pimiento', 'Revuelto vegetariano alto en proteína.', 1, 5, 8, true),
    (v_household_id, 'Cottage con tomate y huevo', 'Snack o desayuno sencillo sin casi preparación.', 1, 4, 6, true),
    (v_household_id, 'Vasito de yogur, proteína y frutos rojos', 'Snack frío y saciante.', 1, 3, 0, true),
    (v_household_id, 'Edamame al limón', 'Snack caliente o frío; solo necesita calentarse.', 1, 3, 4, true),
    (v_household_id, 'Cottage con pepino y zanahoria', 'Snack fresco con verduras crujientes.', 1, 5, 0, true),
    (v_household_id, 'Garbanzos crujientes al pimentón', 'Snack de legumbre para horno o air fryer.', 1, 5, 15, true),
    (v_household_id, 'Ensalada de tofu y edamame', 'Ensalada alta en proteína con ingredientes listos.', 1, 8, 0, true),
    (v_household_id, 'Bowl de tofu, arroz y verduras', 'Bowl rápido con arroz de microondas y verduras congeladas.', 1, 5, 8, true),
    (v_household_id, 'Pasta integral con boloñesa de lentejas', 'Pasta integral con salsa de tomate y lentejas en conserva.', 1, 5, 15, true),
    (v_household_id, 'Ensalada de garbanzos, cottage y verduras', 'Ensalada completa con legumbre y lácteos altos en proteína.', 1, 8, 0, true),
    (v_household_id, 'Chili vegetariano de alubias y soja', 'Chili sencillo con soja texturizada y conservas.', 1, 5, 15, true),
    (v_household_id, 'Frittata de cottage, champiñones y espinaca', 'Cena de sartén con huevos, cottage y verduras.', 1, 7, 10, true),
    (v_household_id, 'Pasta integral cremosa de tofu y espinaca', 'Plato caliente con tofu, tomate y pasta integral.', 1, 5, 15, true),
    (v_household_id, 'Patata baby con cottage y edamame', 'Patata de microondas con topping de proteína.', 1, 5, 8, true),
    (v_household_id, 'Bowl de lentejas y tofu', 'Ensalada templada o fría con lentejas y tofu.', 1, 8, 5, true),
    (v_household_id, 'Pimiento relleno de lentejas y mozzarella', 'Una opción de cocinar algo más, con ingredientes reutilizables.', 1, 10, 25, true)
  on conflict (household_id, title) do update set
    summary = excluded.summary,
    default_servings = excluded.default_servings,
    preparation_minutes = excluded.preparation_minutes,
    cooking_minutes = excluded.cooking_minutes,
    is_active = true,
    updated_at = now();

  insert into public.recipe_ingredients (household_id, dish_id, ingredient_id, quantity, notes)
  select v_household_id, dish.id, ingredient.id, seed.quantity, seed.notes
    from (values
      ('Bol de leche con avena, proteína y plátano', 'Leche semidesnatada', 250.0::numeric, null::text),
      ('Bol de leche con avena, proteína y plátano', 'Avena tradicional', 45.0::numeric, null::text),
      ('Bol de leche con avena, proteína y plátano', 'Proteína whey', 20.0::numeric, 'Puede omitirse o cambiarse por proteína vegetal.'),
      ('Bol de leche con avena, proteína y plátano', 'Plátano', 50.0::numeric, null::text),
      ('Bol de leche con avena, proteína y plátano', 'Semillas de chía', 5.0::numeric, null::text),
      ('Avena nocturna de leche, cacao y proteína', 'Leche semidesnatada', 200.0::numeric, null::text),
      ('Avena nocturna de leche, cacao y proteína', 'Avena tradicional', 40.0::numeric, null::text),
      ('Avena nocturna de leche, cacao y proteína', 'Proteína whey', 20.0::numeric, 'Puede omitirse o cambiarse por proteína vegetal.'),
      ('Avena nocturna de leche, cacao y proteína', 'Cacao puro sin azúcar', 5.0::numeric, null::text),
      ('Avena nocturna de leche, cacao y proteína', 'Semillas de chía', 5.0::numeric, null::text),
      ('Bol de leche con avena, proteína y frutos rojos', 'Leche semidesnatada', 220.0::numeric, null::text),
      ('Bol de leche con avena, proteína y frutos rojos', 'Avena tradicional', 40.0::numeric, null::text),
      ('Bol de leche con avena, proteína y frutos rojos', 'Proteína whey', 20.0::numeric, 'Puede omitirse o cambiarse por proteína vegetal.'),
      ('Bol de leche con avena, proteína y frutos rojos', 'Frutos rojos congelados', 50.0::numeric, null::text),
      ('Bol de leche con avena, proteína y frutos rojos', 'Semillas de chía', 5.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Tofu firme', 150.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Huevo', 1.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Espinaca baby lista', 40.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Cebolla', 20.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Pimiento rojo', 40.0::numeric, null::text),
      ('Tofu revuelto con espinaca y pimiento', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Cottage con tomate y huevo', 'Queso cottage', 100.0::numeric, null::text),
      ('Cottage con tomate y huevo', 'Huevo', 1.0::numeric, null::text),
      ('Cottage con tomate y huevo', 'Tomate cherry', 80.0::numeric, null::text),
      ('Cottage con tomate y huevo', 'Espinaca baby lista', 20.0::numeric, null::text),
      ('Vasito de yogur, proteína y frutos rojos', 'Yogur griego alto en proteína', 170.0::numeric, null::text),
      ('Vasito de yogur, proteína y frutos rojos', 'Proteína whey', 10.0::numeric, 'Opcional.'),
      ('Vasito de yogur, proteína y frutos rojos', 'Frutos rojos congelados', 40.0::numeric, null::text),
      ('Vasito de yogur, proteína y frutos rojos', 'Semillas de chía', 5.0::numeric, null::text),
      ('Edamame al limón', 'Edamame congelado', 150.0::numeric, null::text),
      ('Edamame al limón', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Edamame al limón', 'Salsa de soja reducida en sal', 5.0::numeric, null::text),
      ('Cottage con pepino y zanahoria', 'Queso cottage', 120.0::numeric, null::text),
      ('Cottage con pepino y zanahoria', 'Pepino', 60.0::numeric, null::text),
      ('Cottage con pepino y zanahoria', 'Zanahoria', 40.0::numeric, null::text),
      ('Garbanzos crujientes al pimentón', 'Garbanzos en conserva escurridos', 100.0::numeric, 'Enjuagar y secar.'),
      ('Garbanzos crujientes al pimentón', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Garbanzos crujientes al pimentón', 'Pimentón ahumado', 1.0::numeric, null::text),
      ('Ensalada de tofu y edamame', 'Tofu firme', 120.0::numeric, null::text),
      ('Ensalada de tofu y edamame', 'Edamame congelado', 80.0::numeric, 'Descongelar o calentar.'),
      ('Ensalada de tofu y edamame', 'Hojas de ensalada listas', 50.0::numeric, null::text),
      ('Ensalada de tofu y edamame', 'Pepino', 50.0::numeric, null::text),
      ('Ensalada de tofu y edamame', 'Tomate cherry', 70.0::numeric, null::text),
      ('Ensalada de tofu y edamame', 'Yogur griego alto en proteína', 30.0::numeric, 'Para el aliño.'),
      ('Ensalada de tofu y edamame', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Bowl de tofu, arroz y verduras', 'Tofu firme', 150.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Arroz integral microondas', 125.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Brócoli congelado', 100.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Pimiento rojo', 60.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Cebolla', 20.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Salsa de soja reducida en sal', 10.0::numeric, null::text),
      ('Bowl de tofu, arroz y verduras', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Pasta integral', 75.0::numeric, 'Peso en seco.'),
      ('Pasta integral con boloñesa de lentejas', 'Lentejas en conserva escurridas', 120.0::numeric, 'Enjuagar y escurrir.'),
      ('Pasta integral con boloñesa de lentejas', 'Passata de tomate', 120.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Cebolla', 30.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Zanahoria', 30.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Espinaca baby lista', 30.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Pasta integral con boloñesa de lentejas', 'Mozzarella vegetariana rallada', 15.0::numeric, 'Comprueba que el cuajo sea vegetariano.'),
      ('Ensalada de garbanzos, cottage y verduras', 'Garbanzos en conserva escurridos', 100.0::numeric, 'Enjuagar y escurrir.'),
      ('Ensalada de garbanzos, cottage y verduras', 'Queso cottage', 80.0::numeric, null::text),
      ('Ensalada de garbanzos, cottage y verduras', 'Hojas de ensalada listas', 50.0::numeric, null::text),
      ('Ensalada de garbanzos, cottage y verduras', 'Tomate cherry', 80.0::numeric, null::text),
      ('Ensalada de garbanzos, cottage y verduras', 'Pepino', 50.0::numeric, null::text),
      ('Ensalada de garbanzos, cottage y verduras', 'Pimiento rojo', 40.0::numeric, null::text),
      ('Ensalada de garbanzos, cottage y verduras', 'Yogur griego alto en proteína', 20.0::numeric, 'Para el aliño.'),
      ('Ensalada de garbanzos, cottage y verduras', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Chili vegetariano de alubias y soja', 'Soja texturizada', 25.0::numeric, 'Hidratar según el envase.'),
      ('Chili vegetariano de alubias y soja', 'Alubias rojas en conserva escurridas', 80.0::numeric, 'Enjuagar y escurrir.'),
      ('Chili vegetariano de alubias y soja', 'Alubias negras en conserva escurridas', 80.0::numeric, 'Enjuagar y escurrir.'),
      ('Chili vegetariano de alubias y soja', 'Tomate triturado en lata', 150.0::numeric, null::text),
      ('Chili vegetariano de alubias y soja', 'Cebolla', 30.0::numeric, null::text),
      ('Chili vegetariano de alubias y soja', 'Pimiento rojo', 50.0::numeric, null::text),
      ('Chili vegetariano de alubias y soja', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Chili vegetariano de alubias y soja', 'Yogur griego alto en proteína', 30.0::numeric, 'Para servir.'),
      ('Frittata de cottage, champiñones y espinaca', 'Huevo', 2.0::numeric, null::text),
      ('Frittata de cottage, champiñones y espinaca', 'Queso cottage', 70.0::numeric, null::text),
      ('Frittata de cottage, champiñones y espinaca', 'Champiñones', 80.0::numeric, null::text),
      ('Frittata de cottage, champiñones y espinaca', 'Espinaca baby lista', 40.0::numeric, null::text),
      ('Frittata de cottage, champiñones y espinaca', 'Cebolla', 20.0::numeric, null::text),
      ('Frittata de cottage, champiñones y espinaca', 'Mozzarella vegetariana rallada', 15.0::numeric, 'Comprueba que el cuajo sea vegetariano.'),
      ('Frittata de cottage, champiñones y espinaca', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Pasta integral cremosa de tofu y espinaca', 'Pasta integral', 75.0::numeric, 'Peso en seco.'),
      ('Pasta integral cremosa de tofu y espinaca', 'Tofu firme', 100.0::numeric, null::text),
      ('Pasta integral cremosa de tofu y espinaca', 'Espinaca baby lista', 50.0::numeric, null::text),
      ('Pasta integral cremosa de tofu y espinaca', 'Queso cottage', 40.0::numeric, null::text),
      ('Pasta integral cremosa de tofu y espinaca', 'Passata de tomate', 80.0::numeric, null::text),
      ('Pasta integral cremosa de tofu y espinaca', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Patata baby con cottage y edamame', 'Patata baby', 150.0::numeric, null::text),
      ('Patata baby con cottage y edamame', 'Queso cottage', 100.0::numeric, null::text),
      ('Patata baby con cottage y edamame', 'Edamame congelado', 50.0::numeric, null::text),
      ('Patata baby con cottage y edamame', 'Yogur griego alto en proteína', 20.0::numeric, null::text),
      ('Patata baby con cottage y edamame', 'Espinaca baby lista', 20.0::numeric, null::text),
      ('Bowl de lentejas y tofu', 'Lentejas en conserva escurridas', 120.0::numeric, 'Enjuagar y escurrir.'),
      ('Bowl de lentejas y tofu', 'Tofu firme', 100.0::numeric, null::text),
      ('Bowl de lentejas y tofu', 'Hojas de ensalada listas', 50.0::numeric, null::text),
      ('Bowl de lentejas y tofu', 'Pepino', 50.0::numeric, null::text),
      ('Bowl de lentejas y tofu', 'Tomate cherry', 70.0::numeric, null::text),
      ('Bowl de lentejas y tofu', 'Yogur griego alto en proteína', 20.0::numeric, 'Para el aliño.'),
      ('Bowl de lentejas y tofu', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Pimiento relleno de lentejas y mozzarella', 'Pimiento rojo', 150.0::numeric, 'Abrir y retirar las semillas.'),
      ('Pimiento relleno de lentejas y mozzarella', 'Lentejas en conserva escurridas', 90.0::numeric, 'Enjuagar y escurrir.'),
      ('Pimiento relleno de lentejas y mozzarella', 'Arroz integral microondas', 80.0::numeric, null::text),
      ('Pimiento relleno de lentejas y mozzarella', 'Passata de tomate', 80.0::numeric, null::text),
      ('Pimiento relleno de lentejas y mozzarella', 'Mozzarella vegetariana rallada', 20.0::numeric, 'Comprueba que el cuajo sea vegetariano.'),
      ('Pimiento relleno de lentejas y mozzarella', 'Cebolla', 20.0::numeric, null::text)
    ) as seed(dish_title, ingredient_name, quantity, notes)
    join public.dishes as dish
      on dish.household_id = v_household_id
     and dish.title = seed.dish_title
    join public.ingredients as ingredient
      on ingredient.household_id = v_household_id
     and ingredient.name = seed.ingredient_name
  on conflict (household_id, dish_id, ingredient_id) do update set
    quantity = excluded.quantity,
    notes = excluded.notes;

  insert into public.recipe_steps (household_id, dish_id, position, title, instructions, duration_minutes)
  select v_household_id, dish.id, seed.position, seed.step_title, seed.instructions, seed.duration_minutes
    from (values
      ('Bol de leche con avena, proteína y plátano', 1, 'Mezclar', 'Pon la avena en un bol, añade leche y proteína whey y remueve.', 2),
      ('Bol de leche con avena, proteína y plátano', 2, 'Terminar', 'Añade plátano en rodajas y chía. Se puede comer frío o calentar la leche antes.', 2),
      ('Avena nocturna de leche, cacao y proteína', 1, 'Preparar', 'Mezcla leche, avena, cacao y proteína en un recipiente.', 5),
      ('Avena nocturna de leche, cacao y proteína', 2, 'Reposar', 'Guarda tapado en la nevera toda la noche y remueve antes de comer.', 0),
      ('Bol de leche con avena, proteína y frutos rojos', 1, 'Mezclar', 'Añade leche, avena y proteína a un bol y remueve.', 2),
      ('Bol de leche con avena, proteína y frutos rojos', 2, 'Servir', 'Cubre con frutos rojos y chía; se pueden usar directamente congelados.', 2),
      ('Tofu revuelto con espinaca y pimiento', 1, 'Saltear', 'Calienta el aceite y cocina cebolla y pimiento picados durante unos minutos.', 4),
      ('Tofu revuelto con espinaca y pimiento', 2, 'Terminar', 'Añade tofu desmenuzado, espinaca y huevo. Cocina removiendo hasta que el huevo cuaje.', 6),
      ('Cottage con tomate y huevo', 1, 'Cocinar', 'Cocina el huevo a tu gusto y corta los tomates.', 6),
      ('Cottage con tomate y huevo', 2, 'Montar', 'Sirve el huevo con cottage, espinaca y tomate.', 2),
      ('Vasito de yogur, proteína y frutos rojos', 1, 'Mezclar', 'Remueve el yogur con proteína si la utilizas y añade frutos rojos y chía.', 3),
      ('Edamame al limón', 1, 'Calentar', 'Calienta el edamame siguiendo el envase.', 4),
      ('Edamame al limón', 2, 'Aliñar', 'Añade salsa de soja y zumo de limón.', 1),
      ('Cottage con pepino y zanahoria', 1, 'Preparar', 'Corta pepino y zanahoria en bastones y sírvelos con cottage.', 5),
      ('Garbanzos crujientes al pimentón', 1, 'Secar', 'Enjuaga y seca bien los garbanzos; mézclalos con aceite y pimentón.', 5),
      ('Garbanzos crujientes al pimentón', 2, 'Tostar', 'Cocina en air fryer u horno hasta que estén dorados y crujientes.', 15),
      ('Ensalada de tofu y edamame', 1, 'Preparar', 'Calienta el edamame y corta tofu, pepino y tomate.', 5),
      ('Ensalada de tofu y edamame', 2, 'Montar', 'Sirve sobre las hojas con yogur y limón como aliño.', 3),
      ('Bowl de tofu, arroz y verduras', 1, 'Calentar', 'Calienta el arroz y el brócoli según sus envases.', 6),
      ('Bowl de tofu, arroz y verduras', 2, 'Saltear', 'Dora el tofu con cebolla, pimiento, aceite y salsa de soja; sirve sobre el arroz.', 7),
      ('Pasta integral con boloñesa de lentejas', 1, 'Cocer', 'Cuece la pasta según el envase.', 10),
      ('Pasta integral con boloñesa de lentejas', 2, 'Preparar salsa', 'Saltea cebolla y zanahoria, añade passata, lentejas y espinaca; sirve sobre la pasta.', 10),
      ('Ensalada de garbanzos, cottage y verduras', 1, 'Escurrir', 'Enjuaga y escurre los garbanzos; corta las verduras.', 4),
      ('Ensalada de garbanzos, cottage y verduras', 2, 'Montar', 'Mezcla con cottage y aliña con yogur y limón.', 4),
      ('Chili vegetariano de alubias y soja', 1, 'Hidratar', 'Hidrata la soja texturizada siguiendo el envase.', 5),
      ('Chili vegetariano de alubias y soja', 2, 'Cocinar', 'Saltea cebolla y pimiento; añade soja, alubias y tomate. Cocina a fuego medio y sirve con yogur.', 15),
      ('Frittata de cottage, champiñones y espinaca', 1, 'Mezclar', 'Bate huevos con cottage y añade champiñones, espinaca y cebolla.', 5),
      ('Frittata de cottage, champiñones y espinaca', 2, 'Cuajar', 'Cocina tapado con un poco de aceite hasta que el centro esté firme.', 10),
      ('Pasta integral cremosa de tofu y espinaca', 1, 'Cocer', 'Cuece la pasta integral según el envase.', 10),
      ('Pasta integral cremosa de tofu y espinaca', 2, 'Mezclar', 'Calienta tofu y passata, incorpora espinaca y cottage, y mezcla con la pasta.', 8),
      ('Patata baby con cottage y edamame', 1, 'Calentar', 'Calienta patata y edamame en microondas según sus envases.', 7),
      ('Patata baby con cottage y edamame', 2, 'Servir', 'Abre la patata y añade cottage, edamame, yogur y espinaca.', 3),
      ('Bowl de lentejas y tofu', 1, 'Preparar', 'Enjuaga las lentejas y corta tofu y verduras.', 5),
      ('Bowl de lentejas y tofu', 2, 'Montar', 'Sirve frío o templado sobre las hojas y añade yogur y limón.', 5),
      ('Pimiento relleno de lentejas y mozzarella', 1, 'Rellenar', 'Mezcla lentejas, arroz, passata, cebolla y mozzarella y rellena el pimiento.', 10),
      ('Pimiento relleno de lentejas y mozzarella', 2, 'Hornear', 'Hornea hasta que el pimiento esté tierno y el queso fundido.', 25)
    ) as seed(dish_title, position, step_title, instructions, duration_minutes)
    join public.dishes as dish
      on dish.household_id = v_household_id
     and dish.title = seed.dish_title
  on conflict (household_id, dish_id, position) do update set
    title = excluded.title,
    instructions = excluded.instructions,
    duration_minutes = excluded.duration_minutes,
    updated_at = now();

  insert into public.weekly_menus (household_id, owner_user_id, title, week_start_date, status)
  values (v_household_id, v_owner_user_id, v_menu_title, v_week_start, v_menu_status)
  on conflict (household_id, week_start_date, title) do update set
    owner_user_id = excluded.owner_user_id,
    title = excluded.title,
    status = excluded.status,
    updated_at = now()
  returning id into v_menu_id;

  insert into public.menu_entries (
    household_id, weekly_menu_id, dish_id, planned_for, meal_type, servings, position
  )
  select
    v_household_id,
    v_menu_id,
    dish.id,
    v_week_start + plan.day_offset,
    plan.meal_type,
    1,
    plan.position
  from (values
    (0, 'breakfast', 'Bol de leche con avena, proteína y plátano', 1),
    (0, 'snack', 'Vasito de yogur, proteína y frutos rojos', 1),
    (0, 'lunch', 'Ensalada de tofu y edamame', 1),
    (0, 'snack', 'Cottage con pepino y zanahoria', 2),
    (0, 'dinner', 'Bowl de tofu, arroz y verduras', 1),
    (1, 'breakfast', 'Avena nocturna de leche, cacao y proteína', 1),
    (1, 'snack', 'Edamame al limón', 1),
    (1, 'lunch', 'Pasta integral con boloñesa de lentejas', 1),
    (1, 'snack', 'Vasito de yogur, proteína y frutos rojos', 2),
    (1, 'dinner', 'Chili vegetariano de alubias y soja', 1),
    (2, 'breakfast', 'Bol de leche con avena, proteína y frutos rojos', 1),
    (2, 'snack', 'Cottage con pepino y zanahoria', 1),
    (2, 'lunch', 'Ensalada de garbanzos, cottage y verduras', 1),
    (2, 'snack', 'Edamame al limón', 2),
    (2, 'dinner', 'Frittata de cottage, champiñones y espinaca', 1),
    (3, 'breakfast', 'Bol de leche con avena, proteína y plátano', 1),
    (3, 'snack', 'Edamame al limón', 1),
    (3, 'lunch', 'Bowl de tofu, arroz y verduras', 1),
    (3, 'snack', 'Cottage con pepino y zanahoria', 2),
    (3, 'dinner', 'Pasta integral cremosa de tofu y espinaca', 1),
    (4, 'breakfast', 'Avena nocturna de leche, cacao y proteína', 1),
    (4, 'snack', 'Vasito de yogur, proteína y frutos rojos', 1),
    (4, 'lunch', 'Bowl de lentejas y tofu', 1),
    (4, 'snack', 'Edamame al limón', 2),
    (4, 'dinner', 'Chili vegetariano de alubias y soja', 1),
    (5, 'breakfast', 'Bol de leche con avena, proteína y frutos rojos', 1),
    (5, 'snack', 'Cottage con pepino y zanahoria', 1),
    (5, 'lunch', 'Pimiento relleno de lentejas y mozzarella', 1),
    (5, 'snack', 'Garbanzos crujientes al pimentón', 2),
    (5, 'dinner', 'Frittata de cottage, champiñones y espinaca', 1),
    (6, 'breakfast', 'Bol de leche con avena, proteína y plátano', 1),
    (6, 'snack', 'Edamame al limón', 1),
    (6, 'lunch', 'Ensalada de tofu y edamame', 1),
    (6, 'snack', 'Vasito de yogur, proteína y frutos rojos', 2),
    (6, 'dinner', 'Patata baby con cottage y edamame', 1)
  ) as plan(day_offset, meal_type, dish_title, position)
  join public.dishes as dish
    on dish.household_id = v_household_id
   and dish.title = plan.dish_title
   and dish.is_active
  where not exists (
    select 1
      from public.menu_entries as existing
     where existing.household_id = v_household_id
       and existing.weekly_menu_id = v_menu_id
       and existing.dish_id = dish.id
       and existing.planned_for = v_week_start + plan.day_offset
       and existing.meal_type = plan.meal_type
       and existing.position = plan.position
  );

  raise notice 'Menú vegetariano creado para el hogar %, semana del %, estado %.', v_household_id, v_week_start, v_menu_status;
end;
$$;
