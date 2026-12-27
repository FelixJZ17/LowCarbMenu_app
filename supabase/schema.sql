-- DailyMealsApp — esquema inicial para Supabase (PostgreSQL)
-- Ejecuta este archivo una sola vez desde el SQL Editor de tu proyecto.
-- Los datos pertenecen a un hogar compartido. Cada cuenta puede pertenecer
-- a un único hogar en esta primera versión; los miembros comparten su contenido.
-- Las cantidades de recetas se guardan en la unidad base (g, ml o ud) y
-- corresponden a dishes.default_servings.

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = public, pg_temp
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create table public.households (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(btrim(name)) between 1 and 100),
  created_by uuid default auth.uid() references auth.users (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.household_members (
  household_id uuid not null references public.households (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null default 'member' check (role in ('admin', 'member')),
  created_at timestamptz not null default now(),
  primary key (household_id, user_id),
  constraint household_members_one_household_per_user_key unique (user_id)
);

create table public.household_invites (
  household_id uuid primary key references public.households (id) on delete cascade,
  join_code text not null unique default upper(replace(gen_random_uuid()::text, '-', '')),
  created_at timestamptz not null default now()
);

-- Funciones auxiliares SECURITY DEFINER: evitan la recursión de RLS al comprobar
-- membresías. Tienen search_path vacío y usan nombres de tabla cualificados.
create or replace function public.is_household_member(target_household_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
      from public.household_members as member
     where member.household_id = target_household_id
       and member.user_id = (select auth.uid())
  );
$$;

create or replace function public.is_household_admin(target_household_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
      from public.household_members as member
     where member.household_id = target_household_id
       and member.user_id = (select auth.uid())
       and member.role = 'admin'
  );
$$;

create or replace function public.is_household_creator(target_household_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
      from public.households as household
     where household.id = target_household_id
       and household.created_by = (select auth.uid())
  );
$$;

create or replace function public.current_household_id()
returns uuid
language sql
stable
security definer
set search_path = ''
as $$
  select member.household_id
    from public.household_members as member
   where member.user_id = (select auth.uid())
   limit 1;
$$;

-- Permite que la app cree el hogar y su primer miembro en una sola transacción.
create or replace function public.create_household(p_name text)
returns uuid
language plpgsql
security invoker
set search_path = public, pg_temp
as $$
declare
  new_household_id uuid;
  current_user_id uuid := auth.uid();
begin
  if current_user_id is null then
    raise exception 'Debes iniciar sesión para crear un hogar.' using errcode = '42501';
  end if;

  if exists (
    select 1
      from public.household_members
     where user_id = current_user_id
  ) then
    raise exception 'Tu cuenta ya pertenece a un hogar.' using errcode = '23505';
  end if;

  insert into public.households (name, created_by)
  values (btrim(p_name), current_user_id)
  returning id into new_household_id;

  insert into public.household_members (household_id, user_id, role)
  values (new_household_id, current_user_id, 'admin');

  insert into public.household_invites (household_id)
  values (new_household_id);

  return new_household_id;
end;
$$;

-- Un usuario sin hogar puede unirse mediante un código secreto compartido por un admin.
create or replace function public.join_household(p_join_code text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  current_user_id uuid := (select auth.uid());
  target_household_id uuid;
begin
  if current_user_id is null then
    raise exception 'Debes iniciar sesión para unirte a un hogar.' using errcode = '42501';
  end if;

  if exists (
    select 1
      from public.household_members as member
     where member.user_id = current_user_id
  ) then
    raise exception 'Tu cuenta ya pertenece a un hogar.' using errcode = '23505';
  end if;

  select household.id
    into target_household_id
    from public.household_invites as invite
   where invite.join_code = upper(btrim(p_join_code));

  if target_household_id is null then
    raise exception 'El código de invitación no es válido.' using errcode = '22023';
  end if;

  insert into public.household_members (household_id, user_id, role)
  values (target_household_id, current_user_id, 'member');

  return target_household_id;
end;
$$;

create table public.supermarkets (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 80),
  website_url text,
  logo_path text,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint supermarkets_household_name_key unique (household_id, name),
  constraint supermarkets_household_id_key unique (household_id, id)
);

create table public.ingredients (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  category text,
  notes text,
  base_unit text not null default 'g' check (base_unit in ('g', 'ml', 'ud')),
  calories_per_100g numeric(10, 2) check (calories_per_100g >= 0),
  protein_per_100g numeric(10, 2) check (protein_per_100g >= 0),
  fat_per_100g numeric(10, 2) check (fat_per_100g >= 0),
  carbohydrates_per_100g numeric(10, 2) check (carbohydrates_per_100g >= 0),
  weight_per_unit_g numeric(10, 2) check (weight_per_unit_g > 0),
  rating numeric(3, 1) check (rating between 0 and 10),
  price numeric(12, 2) check (price >= 0),
  package_quantity numeric(12, 3) not null default 1 check (package_quantity > 0),
  package_unit text not null default 'ud' check (package_unit in ('g', 'kg', 'ml', 'l', 'ud', 'pack')),
  preferred_supermarket_id uuid,
  image_path text,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint ingredients_household_name_key unique (household_id, name),
  constraint ingredients_household_id_key unique (household_id, id),
  constraint ingredients_supermarket_household_fk
    foreign key (household_id, preferred_supermarket_id)
    references public.supermarkets (household_id, id)
    on delete no action deferrable initially deferred
);

create table public.dishes (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  title text not null check (char_length(btrim(title)) between 1 and 140),
  summary text,
  default_servings numeric(6, 2) not null default 1 check (default_servings > 0),
  preparation_minutes integer check (preparation_minutes >= 0),
  cooking_minutes integer check (cooking_minutes >= 0),
  cover_image_path text,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint dishes_household_title_key unique (household_id, title),
  constraint dishes_household_id_key unique (household_id, id)
);

create table public.recipe_ingredients (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  dish_id uuid not null,
  ingredient_id uuid not null,
  quantity numeric(12, 3) not null check (quantity > 0),
  notes text,
  created_at timestamptz not null default now(),
  constraint recipe_ingredients_household_id_key unique (household_id, id),
  constraint recipe_ingredients_dish_fk
    foreign key (household_id, dish_id)
    references public.dishes (household_id, id)
    on delete cascade,
  constraint recipe_ingredients_ingredient_fk
    foreign key (household_id, ingredient_id)
    references public.ingredients (household_id, id)
    on delete no action deferrable initially deferred,
  constraint recipe_ingredients_dish_ingredient_key unique (household_id, dish_id, ingredient_id)
);

create table public.recipe_steps (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  dish_id uuid not null,
  position integer not null check (position > 0),
  title text,
  instructions text not null check (char_length(btrim(instructions)) > 0),
  duration_minutes integer check (duration_minutes >= 0),
  image_path text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint recipe_steps_household_id_key unique (household_id, id),
  constraint recipe_steps_dish_fk
    foreign key (household_id, dish_id)
    references public.dishes (household_id, id)
    on delete cascade,
  constraint recipe_steps_position_key unique (household_id, dish_id, position)
);

create table public.weekly_menus (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  title text not null default 'Menú semanal',
  week_start_date date not null check (extract(isodow from week_start_date) = 1),
  owner_user_id uuid references auth.users (id) on delete set null,
  status text not null default 'planning' check (status in ('planning', 'active', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint weekly_menus_household_week_title_key unique (household_id, week_start_date, title),
  constraint weekly_menus_household_id_key unique (household_id, id)
);

create index weekly_menus_owner_status_idx
  on public.weekly_menus (household_id, owner_user_id, status, week_start_date);

create table public.menu_entries (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  weekly_menu_id uuid not null,
  dish_id uuid not null,
  planned_for date not null,
  meal_type text not null check (meal_type in ('breakfast', 'snack', 'lunch', 'dinner', 'other')),
  servings numeric(6, 2) not null default 1 check (servings > 0),
  position integer not null default 0,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint menu_entries_household_id_key unique (household_id, id),
  constraint menu_entries_menu_fk
    foreign key (household_id, weekly_menu_id)
    references public.weekly_menus (household_id, id)
    on delete cascade,
  constraint menu_entries_dish_fk
    foreign key (household_id, dish_id)
    references public.dishes (household_id, id)
    on delete no action deferrable initially deferred
);

create index menu_entries_menu_day_meal_idx
  on public.menu_entries (household_id, weekly_menu_id, planned_for, meal_type, position);

create table public.shopping_lists (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  weekly_menu_id uuid not null,
  owner_user_id uuid references auth.users (id) on delete cascade,
  owner_scope_key uuid generated always as (coalesce(owner_user_id, '00000000-0000-0000-0000-000000000000'::uuid)) stored,
  status text not null default 'open' check (status in ('open', 'completed')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint shopping_lists_menu_owner_key unique (household_id, weekly_menu_id, owner_scope_key),
  constraint shopping_lists_household_id_key unique (household_id, id),
  constraint shopping_lists_menu_fk
    foreign key (household_id, weekly_menu_id)
    references public.weekly_menus (household_id, id)
    on delete cascade
);

create table public.shopping_list_items (
  id uuid primary key default gen_random_uuid(),
  household_id uuid not null default public.current_household_id()
    references public.households (id) on delete cascade,
  shopping_list_id uuid not null,
  ingredient_id uuid,
  supermarket_id uuid,
  name_snapshot text not null check (char_length(btrim(name_snapshot)) between 1 and 140),
  quantity numeric(12, 3) check (quantity > 0),
  unit text check (unit in ('g', 'ml', 'ud')),
  is_checked boolean not null default false,
  checked_at timestamptz,
  is_custom boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint shopping_list_items_household_id_key unique (household_id, id),
  constraint shopping_list_items_list_fk
    foreign key (household_id, shopping_list_id)
    references public.shopping_lists (household_id, id)
    on delete cascade,
  constraint shopping_list_items_ingredient_fk
    foreign key (household_id, ingredient_id)
    references public.ingredients (household_id, id)
    on delete no action deferrable initially deferred,
  constraint shopping_list_items_supermarket_fk
    foreign key (household_id, supermarket_id)
    references public.supermarkets (household_id, id)
    on delete no action deferrable initially deferred,
  constraint shopping_list_items_ingredient_shape_check
    check (
      (ingredient_id is not null and is_custom = false and quantity is not null and unit is not null)
      or (ingredient_id is null and is_custom = true)
    ),
  constraint shopping_list_items_one_per_ingredient_key
    unique (household_id, shopping_list_id, ingredient_id)
);

create index shopping_list_items_store_idx
  on public.shopping_list_items (household_id, shopping_list_id, supermarket_id, is_checked);

-- Evita colocar una comida fuera de la semana a la que pertenece el menú.
create or replace function public.ensure_menu_entry_date_in_week()
returns trigger
language plpgsql
set search_path = public, pg_temp
as $$
declare
  menu_week_start date;
begin
  select week_start_date
    into menu_week_start
    from public.weekly_menus
   where id = new.weekly_menu_id
     and household_id = new.household_id;

  if menu_week_start is null then
    raise exception 'No se encontró el menú semanal para esta entrada.' using errcode = '23503';
  end if;

  if new.planned_for < menu_week_start or new.planned_for >= menu_week_start + 7 then
    raise exception 'La fecha de la comida debe estar dentro de la semana del menú.' using errcode = '23514';
  end if;

  return new;
end;
$$;

create trigger menu_entries_date_in_week
before insert or update of weekly_menu_id, planned_for, household_id
on public.menu_entries
for each row execute function public.ensure_menu_entry_date_in_week();

-- Genera o actualiza la lista desde las recetas de todos los menús activos del hogar.
-- Las cantidades de recipe_ingredients son por default_servings del plato;
-- servings del menú se usan para escalar y los checks de compra se conservan.
create or replace function public.generate_shopping_list(
  p_weekly_menu_id uuid,
  p_owner_user_id uuid default null
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  current_user_id uuid := (select auth.uid());
  current_household_id uuid;
  current_shopping_list_id uuid;
begin
  if current_user_id is null then
    raise exception 'Debes iniciar sesión para generar la lista.' using errcode = '42501';
  end if;

  if p_owner_user_id is not null and p_owner_user_id <> current_user_id then
    raise exception 'Solo puedes generar la lista de tus propios menús.' using errcode = '42501';
  end if;

   select weekly_menu.household_id
     into current_household_id
     from public.weekly_menus as weekly_menu
   where weekly_menu.id = p_weekly_menu_id
     and weekly_menu.status = 'active'
     and public.is_household_member(weekly_menu.household_id);

  if current_household_id is null then
    raise exception 'No se encontró un menú activo al que tengas acceso.' using errcode = '22023';
  end if;

  if p_owner_user_id is not null and not exists (
    select 1
      from public.weekly_menus as owned_menu
     where owned_menu.household_id = current_household_id
       and owned_menu.owner_user_id = p_owner_user_id
       and owned_menu.status = 'active'
  ) then
    raise exception 'No tienes menús activos asignados en este hogar.' using errcode = '22023';
  end if;

  insert into public.shopping_lists (household_id, weekly_menu_id, owner_user_id, status)
  values (current_household_id, p_weekly_menu_id, p_owner_user_id, 'open')
  on conflict on constraint shopping_lists_menu_owner_key
  do update set status = 'open', updated_at = now()
  returning id into current_shopping_list_id;

  insert into public.shopping_list_items (
    household_id,
    shopping_list_id,
    ingredient_id,
    supermarket_id,
    name_snapshot,
    quantity,
    unit,
    is_custom
  )
  select
    current_household_id,
    current_shopping_list_id,
    ingredient.id,
    ingredient.preferred_supermarket_id,
    ingredient.name,
    sum(recipe_ingredient.quantity * menu_entry.servings / dish.default_servings),
    ingredient.base_unit,
    false
  from public.menu_entries as menu_entry
  join public.dishes as dish
    on dish.household_id = menu_entry.household_id
   and dish.id = menu_entry.dish_id
  join public.recipe_ingredients as recipe_ingredient
    on recipe_ingredient.household_id = dish.household_id
   and recipe_ingredient.dish_id = dish.id
  join public.ingredients as ingredient
    on ingredient.household_id = recipe_ingredient.household_id
   and ingredient.id = recipe_ingredient.ingredient_id
  where menu_entry.household_id = current_household_id
     and menu_entry.weekly_menu_id in (
      select active_menu.id
        from public.weekly_menus as active_menu
        where active_menu.household_id = current_household_id
          and active_menu.status = 'active'
          and (p_owner_user_id is null or active_menu.owner_user_id = p_owner_user_id)
     )
    and dish.is_active
    and ingredient.is_active
  group by ingredient.id, ingredient.name, ingredient.base_unit, ingredient.preferred_supermarket_id
  on conflict (household_id, shopping_list_id, ingredient_id)
  do update set
    supermarket_id = excluded.supermarket_id,
    name_snapshot = excluded.name_snapshot,
    quantity = excluded.quantity,
    unit = excluded.unit,
    updated_at = now();

  delete from public.shopping_list_items as item
   where item.household_id = current_household_id
     and item.shopping_list_id = current_shopping_list_id
     and item.is_custom = false
     and not exists (
       select 1
         from public.menu_entries as menu_entry
         join public.dishes as dish
           on dish.household_id = menu_entry.household_id
          and dish.id = menu_entry.dish_id
         join public.recipe_ingredients as recipe_ingredient
           on recipe_ingredient.household_id = dish.household_id
          and recipe_ingredient.dish_id = dish.id
         join public.ingredients as ingredient
           on ingredient.household_id = recipe_ingredient.household_id
          and ingredient.id = recipe_ingredient.ingredient_id
        where menu_entry.household_id = current_household_id
           and menu_entry.weekly_menu_id in (
             select active_menu.id
              from public.weekly_menus as active_menu
              where active_menu.household_id = current_household_id
                and active_menu.status = 'active'
                and (p_owner_user_id is null or active_menu.owner_user_id = p_owner_user_id)
           )
          and dish.is_active
          and ingredient.is_active
          and ingredient.id = item.ingredient_id
     );

  return current_shopping_list_id;
end;
$$;

-- Los miembros pueden elegir qué menús están activos, pero no editar su contenido.
create or replace function public.set_weekly_menu_status(p_weekly_menu_id uuid, p_status text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  current_user_id uuid := (select auth.uid());
  target_household_id uuid;
begin
  if current_user_id is null then
    raise exception 'Debes iniciar sesión para cambiar el menú.' using errcode = '42501';
  end if;

  if p_status not in ('planning', 'active', 'archived') then
    raise exception 'El estado del menú no es válido.' using errcode = '22023';
  end if;

  select weekly_menu.household_id
    into target_household_id
    from public.weekly_menus as weekly_menu
   where weekly_menu.id = p_weekly_menu_id
     and public.is_household_member(weekly_menu.household_id);

  if target_household_id is null then
    raise exception 'No se encontró el menú o no tienes acceso.' using errcode = '22023';
  end if;

  update public.weekly_menus
     set status = p_status
   where id = p_weekly_menu_id
     and household_id = target_household_id;

  return p_weekly_menu_id;
end;
$$;

-- RLS para el hogar y su lista de miembros.
alter table public.households enable row level security;
create policy household_select on public.households
  for select to authenticated
  using (public.is_household_member(id) or created_by = (select auth.uid()));
create policy household_insert on public.households
  for insert to authenticated
  with check (created_by = (select auth.uid()));
create policy household_admin_update on public.households
  for update to authenticated
  using (public.is_household_admin(id))
  with check (public.is_household_admin(id));
create policy household_admin_delete on public.households
  for delete to authenticated
  using (public.is_household_admin(id));

alter table public.household_members enable row level security;
create policy household_members_select on public.household_members
  for select to authenticated
  using (public.is_household_member(household_id));
create policy household_members_insert on public.household_members
  for insert to authenticated
  with check (
    (user_id = (select auth.uid()) and role = 'admin' and public.is_household_creator(household_id))
    or (role = 'member' and public.is_household_admin(household_id))
  );
create policy household_members_admin_update on public.household_members
  for update to authenticated
  using (public.is_household_admin(household_id))
  with check (public.is_household_admin(household_id));
create policy household_members_admin_or_self_delete on public.household_members
  for delete to authenticated
  using (user_id = (select auth.uid()) or public.is_household_admin(household_id));

alter table public.household_invites enable row level security;
create policy household_invites_admin_access on public.household_invites
  for all to authenticated
  using (public.is_household_admin(household_id))
  with check (public.is_household_admin(household_id));

-- Todos los miembros leen. Solo admins crean/editan/eliminan datos; los miembros
-- pueden actualizar únicamente las marcas de compra (la función trigger lo limita).
do $$
declare
  table_name text;
begin
  foreach table_name in array array[
    'supermarkets', 'ingredients', 'dishes', 'recipe_ingredients', 'recipe_steps',
    'weekly_menus', 'menu_entries', 'shopping_lists', 'shopping_list_items'
  ] loop
    execute format('alter table public.%I enable row level security', table_name);
    execute format('create policy household_access on public.%I for select to authenticated using (public.is_household_member(household_id))', table_name);
    execute format('create policy admin_insert on public.%I for insert to authenticated with check (public.is_household_admin(household_id))', table_name);
    execute format('create policy admin_update on public.%I for update to authenticated using (public.is_household_admin(household_id)) with check (public.is_household_admin(household_id))', table_name);
    execute format('create policy admin_delete on public.%I for delete to authenticated using (public.is_household_admin(household_id))', table_name);
  end loop;

  -- Los miembros pueden marcar productos comprados; la creación sigue siendo admin-only.
  execute 'drop policy admin_update on public.shopping_list_items';
  execute 'create policy household_member_check_update on public.shopping_list_items for update to authenticated using (public.is_household_member(household_id)) with check (public.is_household_member(household_id))';
end;
$$;

-- Timestamps de edición mantenidos por la base de datos.
do $$
declare
  table_name text;
begin
  foreach table_name in array array[
    'households', 'supermarkets', 'ingredients', 'dishes', 'recipe_steps',
    'weekly_menus', 'menu_entries', 'shopping_lists', 'shopping_list_items'
  ] loop
    execute format('create trigger set_updated_at before update on public.%I for each row execute function public.set_updated_at()', table_name);
  end loop;
end;
$$;

grant usage on schema public to authenticated;
grant select, insert, update, delete on
  public.households,
  public.household_members,
  public.household_invites,
  public.supermarkets,
  public.ingredients,
  public.dishes,
  public.recipe_ingredients,
  public.recipe_steps,
  public.weekly_menus,
  public.menu_entries,
  public.shopping_lists,
  public.shopping_list_items
to authenticated;

revoke update on table public.shopping_list_items from public, anon, authenticated;
grant update (is_checked, checked_at) on table public.shopping_list_items to authenticated;

revoke all on function public.is_household_member(uuid) from public;
revoke all on function public.is_household_admin(uuid) from public;
revoke all on function public.is_household_creator(uuid) from public;
revoke all on function public.current_household_id() from public;
revoke all on function public.create_household(text) from public;
revoke all on function public.join_household(text) from public;
revoke all on function public.generate_shopping_list(uuid, uuid) from public;
revoke all on function public.set_weekly_menu_status(uuid, text) from public;
grant execute on function public.is_household_member(uuid) to authenticated;
grant execute on function public.is_household_admin(uuid) to authenticated;
grant execute on function public.is_household_creator(uuid) to authenticated;
grant execute on function public.current_household_id() to authenticated;
grant execute on function public.create_household(text) to authenticated;
grant execute on function public.join_household(text) to authenticated;
grant execute on function public.generate_shopping_list(uuid, uuid) to authenticated;
grant execute on function public.set_weekly_menu_status(uuid, text) to authenticated;

-- Bucket privado. Las rutas empiezan por el UUID del hogar y usan una categoría:
-- <household-uuid>/dishes/<uuid>.webp, ingredients, supermarkets o steps.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'recipe-media',
  'recipe-media',
  false,
  5242880,
  array['image/jpeg', 'image/png', 'image/webp', 'image/avif']
)
on conflict (id) do update
  set public = false,
      file_size_limit = excluded.file_size_limit,
      allowed_mime_types = excluded.allowed_mime_types;

create policy recipe_media_household_read
  on storage.objects for select to authenticated
  using (
    bucket_id = 'recipe-media'
    and public.is_household_member((storage.foldername(name))[1]::uuid)
    and (storage.foldername(name))[2] in ('ingredients', 'dishes', 'steps', 'supermarkets')
  );

create policy recipe_media_household_upload
  on storage.objects for insert to authenticated
  with check (
    bucket_id = 'recipe-media'
    and public.is_household_admin((storage.foldername(name))[1]::uuid)
    and (storage.foldername(name))[2] in ('ingredients', 'dishes', 'steps', 'supermarkets')
  );

create policy recipe_media_household_update
  on storage.objects for update to authenticated
  using (
    bucket_id = 'recipe-media'
    and public.is_household_admin((storage.foldername(name))[1]::uuid)
    and (storage.foldername(name))[2] in ('ingredients', 'dishes', 'steps', 'supermarkets')
  )
  with check (
    bucket_id = 'recipe-media'
    and public.is_household_admin((storage.foldername(name))[1]::uuid)
    and (storage.foldername(name))[2] in ('ingredients', 'dishes', 'steps', 'supermarkets')
  );

create policy recipe_media_household_delete
  on storage.objects for delete to authenticated
  using (
    bucket_id = 'recipe-media'
    and public.is_household_admin((storage.foldername(name))[1]::uuid)
    and (storage.foldername(name))[2] in ('ingredients', 'dishes', 'steps', 'supermarkets')
  );
