-- DailyMealsApp — ejemplo de menú alto en proteína, saciante y rápido.
-- Precios estimados en AUD para Australia; pueden cambiar según ciudad/tienda.
-- Pensado como semana de muestra para 1 adulto, con carbohidratos moderados
-- (no es un plan keto estricto). Las cantidades son orientativas.
--
-- Antes de ejecutar:
-- 1) Copia el UUID de tu hogar desde public.households.
-- 2) Sustituye el UUID cero de v_household_id por ese UUID.
-- 3) Ejecuta este archivo después de schema.sql, desde Supabase SQL Editor.
-- El script no pisa otro menú activo ni un menú ya existente con otro título.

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

  -- Si se vuelve a ejecutar, reutiliza la semana del mismo menú de ejemplo.
  select id, week_start_date
    into v_menu_id, v_week_start
    from public.weekly_menus
   where household_id = v_household_id
     and title = v_menu_title
   order by created_at desc
   limit 1;

  if v_week_start is null then
    select coalesce(
      max(week_start_date) + 7,
      date_trunc('week', current_date + interval '7 days')::date
    )
      into v_week_start
      from public.weekly_menus
     where household_id = v_household_id;
  end if;

  select case when exists (
    select 1 from public.weekly_menus
     where household_id = v_household_id
       and status = 'active'
       and id is distinct from v_menu_id
  ) then 'planning' else 'active' end
    into v_menu_status;

  -- Supermercados solicitados. Los logos se dejan vacíos para usar el marcador genérico.
  insert into public.supermarkets (household_id, name, website_url, is_active)
  values
    (v_household_id, 'Aldi', 'https://www.aldi.com.au/', true),
    (v_household_id, 'Woolworths', 'https://www.woolworths.com.au/', true),
    (v_household_id, 'Foodland', 'https://www.foodlandsa.com.au/', true),
    (v_household_id, 'Coles', 'https://www.coles.com.au/', true)
  on conflict (household_id, name) do update
    set website_url = excluded.website_url,
        is_active = true,
        updated_at = now();

  -- Valores nutricionales aproximados por 100 g. El precio es el del paquete indicado.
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
    ('Yogur griego alto en proteína', 'Lácteos', null::text, 'g', 59.0, 10.0, 0.4, 3.6, 9.0, 6.50, 1000.0, 'g', 'Aldi'),
    ('Semillas de chía', 'Semillas', null::text, 'g', 486.0, 16.5, 30.7, 42.1, 8.5, 4.50, 200.0, 'g', 'Aldi'),
    ('Frutos rojos congelados', 'Fruta', null::text, 'g', 50.0, 1.0, 0.5, 12.0, 8.5, 5.50, 500.0, 'g', 'Aldi'),
    ('Proteína whey', 'Suplementos', 'Opcional en las recetas; puede omitirse.', 'g', 400.0, 80.0, 6.0, 8.0, 7.5, 25.00, 500.0, 'g', 'Woolworths'),
    ('Huevo', 'Lácteos y huevos', 'Datos por 100 g de parte comestible.', 'ud', 143.0, 13.0, 9.5, 0.7, 9.5, 6.00, 12.0, 'ud', 'Foodland'),
    ('Queso cottage', 'Lácteos', null::text, 'g', 92.0, 12.0, 3.0, 3.8, 9.0, 5.50, 500.0, 'g', 'Coles'),
    ('Atún en agua, lata', 'Conservas', 'Valores aproximados del producto escurrido.', 'ud', 116.0, 26.0, 1.0, 0.0, 9.5, 5.80, 4.0, 'pack', 'Aldi'),
    ('Salmón en conserva, lata', 'Conservas', 'Valores aproximados del producto escurrido.', 'ud', 141.0, 20.0, 6.0, 0.0, 9.0, 6.50, 2.0, 'pack', 'Woolworths'),
    ('Pollo asado listo', 'Carne preparada', 'Cantidad de receta en gramos de carne ya cocinada.', 'g', 190.0, 29.0, 8.0, 0.0, 9.5, 12.00, 1.0, 'ud', 'Woolworths'),
    ('Garbanzos en conserva escurridos', 'Conservas', null::text, 'g', 164.0, 8.9, 2.6, 27.4, 8.0, 1.20, 400.0, 'g', 'Foodland'),
    ('Hojas de ensalada listas', 'Verdura preparada', null::text, 'g', 20.0, 2.0, 0.3, 3.5, 8.5, 3.50, 120.0, 'g', 'Aldi'),
    ('Tomate cherry', 'Verdura', null::text, 'g', 18.0, 0.9, 0.2, 3.9, 8.5, 3.50, 250.0, 'g', 'Coles'),
    ('Pepino', 'Verdura', null::text, 'g', 15.0, 0.7, 0.1, 3.6, 8.5, 2.00, 1.0, 'ud', 'Coles'),
    ('Aguacate', 'Fruta', null::text, 'g', 160.0, 2.0, 14.7, 8.5, 8.5, 2.50, 1.0, 'ud', 'Foodland'),
    ('Arroz de coliflor congelado', 'Verdura preparada', null::text, 'g', 25.0, 1.9, 0.3, 4.0, 8.5, 4.50, 500.0, 'g', 'Aldi'),
    ('Brócoli congelado', 'Verdura preparada', null::text, 'g', 34.0, 2.8, 0.4, 7.0, 8.5, 3.50, 500.0, 'g', 'Aldi'),
    ('Pavo picado magro', 'Carne', null::text, 'g', 150.0, 21.0, 7.0, 0.0, 8.5, 8.00, 500.0, 'g', 'Coles'),
    ('Tomate triturado en lata', 'Conservas', null::text, 'g', 24.0, 1.2, 0.2, 4.2, 8.5, 1.20, 400.0, 'g', 'Foodland'),
    ('Alubias rojas en conserva escurridas', 'Conservas', null::text, 'g', 127.0, 8.7, 0.5, 22.8, 8.0, 1.20, 400.0, 'g', 'Aldi'),
    ('Espinaca baby lista', 'Verdura preparada', null::text, 'g', 23.0, 2.9, 0.4, 3.6, 9.0, 2.50, 120.0, 'g', 'Foodland'),
    ('Aceite de oliva', 'Despensa', null::text, 'ml', 884.0, 0.0, 100.0, 0.0, 8.5, 12.00, 1.0, 'l', 'Coles'),
    ('Limón', 'Fruta', null::text, 'ud', 29.0, 1.1, 0.3, 9.3, 8.0, 1.20, 1.0, 'ud', 'Woolworths'),
    ('Patata baby', 'Verdura', 'Para una opción más baja en carbohidratos, reduce o elimina esta guarnición.', 'g', 77.0, 2.0, 0.1, 17.0, 8.0, 4.50, 1000.0, 'g', 'Aldi')
  ) as seed(name, category, notes, base_unit, calories, protein, fat, carbohydrates, rating, price_aud, package_quantity, package_unit, supermarket_name)
  join public.supermarkets as store
    on store.household_id = v_household_id
   and store.name = seed.supermarket_name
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

  -- Peso comestible aproximado para convertir cantidades en unidades a gramos.
  update public.ingredients
     set weight_per_unit_g = case name
       when 'Huevo' then 50
       when 'Atún en agua, lata' then 100
       when 'Salmón en conserva, lata' then 100
       when 'Pollo asado listo' then 1000
       when 'Pepino' then 300
       when 'Aguacate' then 150
       when 'Limón' then 58
       else weight_per_unit_g
     end
   where household_id = v_household_id
     and name in ('Huevo', 'Atún en agua, lata', 'Salmón en conserva, lata', 'Pollo asado listo', 'Pepino', 'Aguacate', 'Limón');

  insert into public.dishes (
    household_id, title, summary, default_servings,
    preparation_minutes, cooking_minutes, is_active
  )
  values
    (v_household_id, 'Yogur proteico con chía y frutos rojos', 'Desayuno frío, saciante y listo en minutos.', 1, 5, 0, true),
    (v_household_id, 'Huevos con cottage y espinaca', 'Huevos rápidos con queso cottage y hojas verdes.', 1, 3, 7, true),
    (v_household_id, 'Revuelto de cottage y tomate', 'Revuelto caliente con tomate y extra de proteína.', 1, 3, 7, true),
    (v_household_id, 'Vasito de yogur con proteína', 'Snack frío que no requiere cocinar.', 1, 2, 0, true),
    (v_household_id, 'Cottage con pepino y limón', 'Snack fresco, alto en proteína y fácil de preparar.', 1, 3, 0, true),
    (v_household_id, 'Tazas de lechuga con atún', 'Atún de lata servido en hojas de ensalada.', 1, 5, 0, true),
    (v_household_id, 'Ensalada rápida de atún y garbanzos', 'Ensalada completa con productos listos para consumir.', 1, 8, 0, true),
    (v_household_id, 'Bowl de pollo asado y ensalada', 'Pollo ya cocinado con ensalada y aguacate.', 1, 7, 0, true),
    (v_household_id, 'Ensalada de salmón y aguacate', 'Salmón en conserva con verduras frescas.', 1, 7, 0, true),
    (v_household_id, 'Bowl de pollo con arroz de coliflor', 'Plato caliente usando pollo preparado y verduras congeladas.', 1, 5, 8, true),
    (v_household_id, 'Chili rápido de pavo y alubias', 'Una sartén, carne magra y conservas.', 1, 5, 15, true),
    (v_household_id, 'Frittata de cottage y espinaca', 'Cena sencilla de huevos, cottage y verduras.', 1, 5, 10, true),
    (v_household_id, 'Salmón con brócoli y patata baby', 'Cena de conserva y verduras; la patata es opcional.', 1, 5, 8, true),
    (v_household_id, 'Wraps de lechuga con pollo y aguacate', 'Rollitos frescos de lechuga con pollo asado.', 1, 7, 0, true)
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
      ('Yogur proteico con chía y frutos rojos', 'Yogur griego alto en proteína', 200.0::numeric, null::text),
      ('Yogur proteico con chía y frutos rojos', 'Semillas de chía', 10.0::numeric, null::text),
      ('Yogur proteico con chía y frutos rojos', 'Frutos rojos congelados', 50.0::numeric, null::text),
      ('Yogur proteico con chía y frutos rojos', 'Proteína whey', 10.0::numeric, 'Opcional.'),
      ('Huevos con cottage y espinaca', 'Huevo', 2.0::numeric, null::text),
      ('Huevos con cottage y espinaca', 'Queso cottage', 80.0::numeric, null::text),
      ('Huevos con cottage y espinaca', 'Espinaca baby lista', 40.0::numeric, null::text),
      ('Huevos con cottage y espinaca', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Revuelto de cottage y tomate', 'Huevo', 2.0::numeric, null::text),
      ('Revuelto de cottage y tomate', 'Queso cottage', 100.0::numeric, null::text),
      ('Revuelto de cottage y tomate', 'Tomate cherry', 80.0::numeric, null::text),
      ('Revuelto de cottage y tomate', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Vasito de yogur con proteína', 'Yogur griego alto en proteína', 170.0::numeric, null::text),
      ('Vasito de yogur con proteína', 'Proteína whey', 10.0::numeric, 'Opcional.'),
      ('Vasito de yogur con proteína', 'Frutos rojos congelados', 30.0::numeric, null::text),
      ('Cottage con pepino y limón', 'Queso cottage', 150.0::numeric, null::text),
      ('Cottage con pepino y limón', 'Pepino', 100.0::numeric, null::text),
      ('Cottage con pepino y limón', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Cottage con pepino y limón', 'Tomate cherry', 50.0::numeric, null::text),
      ('Tazas de lechuga con atún', 'Atún en agua, lata', 1.0::numeric, 'Escurrir.'),
      ('Tazas de lechuga con atún', 'Hojas de ensalada listas', 50.0::numeric, null::text),
      ('Tazas de lechuga con atún', 'Pepino', 60.0::numeric, null::text),
      ('Tazas de lechuga con atún', 'Queso cottage', 20.0::numeric, null::text),
      ('Ensalada rápida de atún y garbanzos', 'Atún en agua, lata', 1.0::numeric, 'Escurrir.'),
      ('Ensalada rápida de atún y garbanzos', 'Garbanzos en conserva escurridos', 80.0::numeric, 'Enjuagar y escurrir.'),
      ('Ensalada rápida de atún y garbanzos', 'Hojas de ensalada listas', 70.0::numeric, null::text),
      ('Ensalada rápida de atún y garbanzos', 'Tomate cherry', 80.0::numeric, null::text),
      ('Ensalada rápida de atún y garbanzos', 'Pepino', 60.0::numeric, null::text),
      ('Ensalada rápida de atún y garbanzos', 'Yogur griego alto en proteína', 30.0::numeric, 'Para el aliño.'),
      ('Ensalada rápida de atún y garbanzos', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Bowl de pollo asado y ensalada', 'Pollo asado listo', 150.0::numeric, 'Carne desmenuzada.'),
      ('Bowl de pollo asado y ensalada', 'Hojas de ensalada listas', 70.0::numeric, null::text),
      ('Bowl de pollo asado y ensalada', 'Tomate cherry', 80.0::numeric, null::text),
      ('Bowl de pollo asado y ensalada', 'Pepino', 80.0::numeric, null::text),
      ('Bowl de pollo asado y ensalada', 'Aguacate', 50.0::numeric, null::text),
      ('Bowl de pollo asado y ensalada', 'Queso cottage', 50.0::numeric, 'Como aliño cremoso.'),
      ('Ensalada de salmón y aguacate', 'Salmón en conserva, lata', 1.0::numeric, 'Escurrir.'),
      ('Ensalada de salmón y aguacate', 'Hojas de ensalada listas', 70.0::numeric, null::text),
      ('Ensalada de salmón y aguacate', 'Aguacate', 50.0::numeric, null::text),
      ('Ensalada de salmón y aguacate', 'Tomate cherry', 70.0::numeric, null::text),
      ('Ensalada de salmón y aguacate', 'Yogur griego alto en proteína', 30.0::numeric, 'Para el aliño.'),
      ('Ensalada de salmón y aguacate', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Bowl de pollo con arroz de coliflor', 'Pollo asado listo', 150.0::numeric, null::text),
      ('Bowl de pollo con arroz de coliflor', 'Arroz de coliflor congelado', 200.0::numeric, null::text),
      ('Bowl de pollo con arroz de coliflor', 'Brócoli congelado', 100.0::numeric, null::text),
      ('Bowl de pollo con arroz de coliflor', 'Queso cottage', 50.0::numeric, 'Para servir.'),
      ('Bowl de pollo con arroz de coliflor', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Chili rápido de pavo y alubias', 'Pavo picado magro', 150.0::numeric, null::text),
      ('Chili rápido de pavo y alubias', 'Alubias rojas en conserva escurridas', 80.0::numeric, 'Enjuagar y escurrir.'),
      ('Chili rápido de pavo y alubias', 'Tomate triturado en lata', 150.0::numeric, null::text),
      ('Chili rápido de pavo y alubias', 'Espinaca baby lista', 30.0::numeric, null::text),
      ('Chili rápido de pavo y alubias', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Chili rápido de pavo y alubias', 'Yogur griego alto en proteína', 30.0::numeric, 'Para servir.'),
      ('Frittata de cottage y espinaca', 'Huevo', 2.0::numeric, null::text),
      ('Frittata de cottage y espinaca', 'Queso cottage', 70.0::numeric, null::text),
      ('Frittata de cottage y espinaca', 'Espinaca baby lista', 50.0::numeric, null::text),
      ('Frittata de cottage y espinaca', 'Tomate cherry', 80.0::numeric, null::text),
      ('Frittata de cottage y espinaca', 'Aceite de oliva', 5.0::numeric, null::text),
      ('Salmón con brócoli y patata baby', 'Salmón en conserva, lata', 1.0::numeric, 'Escurrir.'),
      ('Salmón con brócoli y patata baby', 'Brócoli congelado', 150.0::numeric, null::text),
      ('Salmón con brócoli y patata baby', 'Patata baby', 100.0::numeric, 'Opcional; reduce o elimina para bajar carbohidratos.'),
      ('Salmón con brócoli y patata baby', 'Yogur griego alto en proteína', 30.0::numeric, 'Para la salsa.'),
      ('Salmón con brócoli y patata baby', 'Limón', 0.25::numeric, 'Zumo de un cuarto de limón.'),
      ('Wraps de lechuga con pollo y aguacate', 'Pollo asado listo', 120.0::numeric, null::text),
      ('Wraps de lechuga con pollo y aguacate', 'Hojas de ensalada listas', 60.0::numeric, 'Usar las hojas grandes como wraps.'),
      ('Wraps de lechuga con pollo y aguacate', 'Aguacate', 50.0::numeric, null::text),
      ('Wraps de lechuga con pollo y aguacate', 'Pepino', 50.0::numeric, null::text),
      ('Wraps de lechuga con pollo y aguacate', 'Queso cottage', 25.0::numeric, 'Para el relleno.')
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
      ('Yogur proteico con chía y frutos rojos', 1, 'Mezclar', 'Remueve el yogur con la proteína whey si la utilizas.', 2),
      ('Yogur proteico con chía y frutos rojos', 2, 'Terminar', 'Añade la chía y los frutos rojos. Deja reposar unos minutos.', 3),
      ('Huevos con cottage y espinaca', 1, 'Saltear', 'Calienta el aceite y cocina la espinaca hasta que se ablande.', 2),
      ('Huevos con cottage y espinaca', 2, 'Cocinar', 'Añade los huevos batidos y cocina removiendo. Sirve con cottage.', 5),
      ('Revuelto de cottage y tomate', 1, 'Preparar', 'Bate los huevos y corta los tomates por la mitad.', 2),
      ('Revuelto de cottage y tomate', 2, 'Cocinar', 'Cocina los huevos con el aceite y los tomates. Añade el cottage al servir.', 5),
      ('Vasito de yogur con proteína', 1, 'Mezclar', 'Mezcla el yogur con la whey si la utilizas y cubre con frutos rojos.', 2),
      ('Cottage con pepino y limón', 1, 'Servir', 'Corta el pepino y mezcla el cottage con el zumo de limón. Acompaña con tomate.', 3),
      ('Tazas de lechuga con atún', 1, 'Preparar', 'Escurre el atún y mézclalo con cottage y pepino picado.', 3),
      ('Tazas de lechuga con atún', 2, 'Montar', 'Reparte la mezcla sobre las hojas de ensalada.', 2),
      ('Ensalada rápida de atún y garbanzos', 1, 'Escurrir', 'Enjuaga y escurre los garbanzos y el atún.', 2),
      ('Ensalada rápida de atún y garbanzos', 2, 'Montar', 'Mezcla con las verduras y prepara un aliño rápido de yogur y aceite.', 6),
      ('Bowl de pollo asado y ensalada', 1, 'Preparar', 'Desmenuza el pollo asado y corta el tomate, el pepino y el aguacate.', 5),
      ('Bowl de pollo asado y ensalada', 2, 'Servir', 'Coloca todo sobre las hojas de ensalada y añade cottage.', 2),
      ('Ensalada de salmón y aguacate', 1, 'Preparar', 'Escurre el salmón y corta el aguacate y el tomate.', 4),
      ('Ensalada de salmón y aguacate', 2, 'Aliñar', 'Sirve sobre la ensalada con yogur y zumo de limón.', 3),
      ('Bowl de pollo con arroz de coliflor', 1, 'Calentar', 'Calienta el arroz de coliflor y el brócoli siguiendo el envase.', 6),
      ('Bowl de pollo con arroz de coliflor', 2, 'Montar', 'Añade el pollo desmenuzado, un poco de aceite y cottage.', 2),
      ('Chili rápido de pavo y alubias', 1, 'Dorar', 'Calienta el aceite y cocina el pavo picado hasta que esté hecho.', 7),
      ('Chili rápido de pavo y alubias', 2, 'Terminar', 'Añade tomate, alubias y espinaca. Cocina a fuego medio y sirve con yogur.', 8),
      ('Frittata de cottage y espinaca', 1, 'Mezclar', 'Bate los huevos con el cottage y añade la espinaca y el tomate.', 4),
      ('Frittata de cottage y espinaca', 2, 'Cuajar', 'Cocina con el aceite en una sartén tapada hasta que el centro cuaje.', 8),
      ('Salmón con brócoli y patata baby', 1, 'Calentar', 'Calienta el brócoli y la patata en microondas siguiendo sus envases.', 6),
      ('Salmón con brócoli y patata baby', 2, 'Servir', 'Añade el salmón escurrido y una salsa rápida de yogur y limón.', 2),
      ('Wraps de lechuga con pollo y aguacate', 1, 'Preparar', 'Desmenuza el pollo y corta el pepino y el aguacate.', 5),
      ('Wraps de lechuga con pollo y aguacate', 2, 'Montar', 'Rellena las hojas grandes con pollo, verduras y cottage.', 2)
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
    (0, 'breakfast', 'Yogur proteico con chía y frutos rojos', 1),
    (0, 'snack', 'Vasito de yogur con proteína', 1),
    (0, 'lunch', 'Ensalada rápida de atún y garbanzos', 1),
    (0, 'snack', 'Cottage con pepino y limón', 2),
    (0, 'dinner', 'Bowl de pollo con arroz de coliflor', 1),
    (1, 'breakfast', 'Huevos con cottage y espinaca', 1),
    (1, 'snack', 'Tazas de lechuga con atún', 1),
    (1, 'lunch', 'Bowl de pollo asado y ensalada', 1),
    (1, 'snack', 'Vasito de yogur con proteína', 2),
    (1, 'dinner', 'Salmón con brócoli y patata baby', 1),
    (2, 'breakfast', 'Revuelto de cottage y tomate', 1),
    (2, 'snack', 'Cottage con pepino y limón', 1),
    (2, 'lunch', 'Ensalada de salmón y aguacate', 1),
    (2, 'snack', 'Tazas de lechuga con atún', 2),
    (2, 'dinner', 'Chili rápido de pavo y alubias', 1),
    (3, 'breakfast', 'Yogur proteico con chía y frutos rojos', 1),
    (3, 'snack', 'Vasito de yogur con proteína', 1),
    (3, 'lunch', 'Wraps de lechuga con pollo y aguacate', 1),
    (3, 'snack', 'Cottage con pepino y limón', 2),
    (3, 'dinner', 'Frittata de cottage y espinaca', 1),
    (4, 'breakfast', 'Huevos con cottage y espinaca', 1),
    (4, 'snack', 'Tazas de lechuga con atún', 1),
    (4, 'lunch', 'Ensalada rápida de atún y garbanzos', 1),
    (4, 'snack', 'Vasito de yogur con proteína', 2),
    (4, 'dinner', 'Salmón con brócoli y patata baby', 1),
    (5, 'breakfast', 'Revuelto de cottage y tomate', 1),
    (5, 'snack', 'Cottage con pepino y limón', 1),
    (5, 'lunch', 'Bowl de pollo asado y ensalada', 1),
    (5, 'snack', 'Tazas de lechuga con atún', 2),
    (5, 'dinner', 'Chili rápido de pavo y alubias', 1),
    (6, 'breakfast', 'Huevos con cottage y espinaca', 1),
    (6, 'snack', 'Vasito de yogur con proteína', 1),
    (6, 'lunch', 'Ensalada de salmón y aguacate', 1),
    (6, 'snack', 'Cottage con pepino y limón', 2),
    (6, 'dinner', 'Frittata de cottage y espinaca', 1)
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

  raise notice 'Datos de ejemplo creados para el hogar %, semana del %.', v_household_id, v_week_start;
end;
$$;
