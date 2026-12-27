async function loadVisibleImage(image) {
  const objectPath = image.dataset.lazyPath
  if (!objectPath || image.dataset.loading === 'true') return
  image.dataset.loading = 'true'

  try {
    const response = await fetch(`/media-url?path=${encodeURIComponent(objectPath)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
    if (!response.ok) throw new Error('No se pudo preparar la imagen.')
    const result = await response.json()
    if (!result.url) throw new Error('La imagen no tiene una URL firmada.')
    image.src = result.url
    image.removeAttribute('data-lazy-path')
  } catch {
    replaceWithImagePlaceholder(image)
  }
}

function replaceWithImagePlaceholder(image) {
  const placeholder = document.createElement('div')
  placeholder.className = `image-placeholder ${image.className}`
  placeholder.setAttribute('aria-hidden', 'true')
  const mark = document.createElement('span')
  mark.textContent = '✳'
  placeholder.append(mark)
  image.replaceWith(placeholder)
}

let imageObserver = null
if ('IntersectionObserver' in window) {
  imageObserver = new IntersectionObserver((entries, observer) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return
      observer.unobserve(entry.target)
      void loadVisibleImage(entry.target)
    })
  }, { rootMargin: '180px' })
}

function observeImages(container = document) {
  container.querySelectorAll('img[data-lazy-path]').forEach((image) => {
    image.addEventListener('error', () => replaceWithImagePlaceholder(image), { once: true })
    if (imageObserver) imageObserver.observe(image)
    else void loadVisibleImage(image)
  })
}

function loadRecipeOnOpen(details) {
  const loadRecipe = async () => {
    if (!details.open || details.dataset.loaded === 'true' || details.dataset.loading === 'true') return
    const body = details.querySelector('.recipe-body')
    if (!body) return

    details.dataset.loading = 'true'
    try {
      const response = await fetch(details.dataset.recipeUrl, {
        credentials: 'same-origin',
        headers: { Accept: 'text/html' },
      })
      if (!response.ok) throw new Error('No se pudo cargar la receta. Inténtalo otra vez.')
      body.innerHTML = await response.text()
      details.dataset.loaded = 'true'
      observeImages(body)
    } catch (error) {
      body.textContent = error.message
      body.classList.add('form-error')
      details.dataset.loading = 'false'
    }
  }

  details.addEventListener('toggle', () => void loadRecipe())
  if (details.open) void loadRecipe()
}

function setupAdminLiveSearch() {
  const search = document.querySelector('[data-admin-live-search]')
  if (!search) return

  const rows = [...document.querySelectorAll('[data-admin-search-row]')]
  const count = document.querySelector('#admin-search-count')
  const empty = document.querySelector('#admin-search-empty')
  const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es')

  const filterRows = () => {
    const query = normalize(search.value.trim())
    let visibleCount = 0
    rows.forEach((row) => {
      const matches = !query || normalize(row.textContent).includes(query)
      row.hidden = !matches
      if (matches) visibleCount += 1
    })
    if (count) count.textContent = query ? `${visibleCount} de ${rows.length} resultado(s)` : `${rows.length} registro(s)`
    if (empty) empty.hidden = visibleCount > 0
  }

  search.addEventListener('input', filterRows)
  filterRows()
}

function setupPlannerDishSearch() {
  const search = document.querySelector('[data-planner-dish-search]')
  if (!search) return

  const rows = [...document.querySelectorAll('[data-planner-dish]')]
  const count = document.querySelector('[data-planner-dish-count]')
  const empty = document.querySelector('[data-planner-dish-empty]')
  const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es')

  const filterDishes = () => {
    const query = normalize(search.value.trim())
    let visibleCount = 0
    rows.forEach((row) => {
      const matches = !query || normalize(row.dataset.searchText || row.textContent).includes(query)
      row.hidden = !matches
      if (matches) visibleCount += 1
    })
    if (count) count.textContent = query ? `${visibleCount} de ${rows.length} plato(s)` : `${rows.length} plato(s)`
    if (empty) empty.hidden = visibleCount > 0
  }

  search.addEventListener('input', filterDishes)
  filterDishes()
}

function setupWeeklyMenuPlanner() {
  const calendar = document.querySelector('.week-calendar-grid')
  const dishRows = [...document.querySelectorAll('[data-planner-dish]')]
  if (!calendar || !dishRows.length) return

  const form = document.querySelector('.planner-add-meal form')
  const selectionStatus = document.querySelector('[data-planner-selection-status]')
  const dropStatus = document.querySelector('[data-planner-drop-status]')
  let selectedDish = null
  let submitting = false

  const selectDish = (dishId, dishTitle) => {
    selectedDish = { id: dishId, title: dishTitle }
    dishRows.forEach((row) => {
      const isSelected = row.dataset.dishId === dishId
      row.classList.toggle('is-selected', isSelected)
      const button = row.querySelector('[data-select-planner-dish]')
      if (!button) return
      button.setAttribute('aria-pressed', String(isSelected))
      button.textContent = isSelected ? 'Elegido' : 'Elegir'
    })
    if (selectionStatus) selectionStatus.textContent = `«${dishTitle}» seleccionado. Ahora toca «Añadir aquí» en el día y la comida deseados.`
    if (dropStatus) dropStatus.textContent = `«${dishTitle}» está listo para añadir al menú.`
  }

  const addDishToSlot = (target, dish) => {
    if (!dish || submitting) {
      if (!dish && dropStatus) dropStatus.textContent = 'Elige o arrastra primero un plato de la lista.'
      return
    }
    if (!form) {
      if (dropStatus) dropStatus.textContent = 'No se pudo preparar el formulario para añadir el plato.'
      return
    }

    form.querySelector('[name="dish_id"]').value = dish.id
    form.querySelector('[name="planned_for"]').value = target.dataset.plannedFor
    form.querySelector('[name="meal_type"]').value = target.dataset.mealType
    form.querySelector('[name="servings"]').value = '1'
    form.querySelector('[name="position"]').value = target.dataset.nextPosition || '0'
    form.querySelector('[name="notes"]').value = ''
    submitting = true
    if (dropStatus) dropStatus.textContent = `Añadiendo «${dish.title}» al menú…`
    if (typeof form.requestSubmit === 'function') form.requestSubmit()
    else form.submit()
  }

  dishRows.forEach((row) => {
    row.addEventListener('dragstart', (event) => {
      if (row.getAttribute('draggable') !== 'true') return
      const title = row.querySelector('.planner-dish-copy strong')?.textContent?.trim() || 'Plato'
      event.dataTransfer.effectAllowed = 'copy'
      event.dataTransfer.setData('text/plain', row.dataset.dishId)
      selectDish(row.dataset.dishId, title)
      row.classList.add('is-dragging')
    })
    row.addEventListener('dragend', () => row.classList.remove('is-dragging'))

    row.querySelector('[data-select-planner-dish]')?.addEventListener('click', () => {
      const title = row.querySelector('.planner-dish-copy strong')?.textContent?.trim() || 'Plato'
      const isSelected = selectedDish?.id === row.dataset.dishId
      if (isSelected) {
        selectedDish = null
        row.classList.remove('is-selected')
        row.querySelector('[data-select-planner-dish]').setAttribute('aria-pressed', 'false')
        row.querySelector('[data-select-planner-dish]').textContent = 'Elegir'
        if (selectionStatus) selectionStatus.textContent = 'Elige un plato para añadirlo desde una casilla del calendario.'
        if (dropStatus) dropStatus.textContent = 'Elige un plato en la lista o arrástralo a una casilla.'
      } else {
        selectDish(row.dataset.dishId, title)
      }
    })
  })

  calendar.querySelectorAll('[data-drop-target]').forEach((target) => {
    target.addEventListener('dragover', (event) => {
      event.preventDefault()
      event.dataTransfer.dropEffect = 'copy'
      target.classList.add('is-drop-ready')
    })
    target.addEventListener('dragleave', (event) => {
      if (!target.contains(event.relatedTarget)) target.classList.remove('is-drop-ready')
    })
    target.addEventListener('drop', (event) => {
      event.preventDefault()
      target.classList.remove('is-drop-ready')
      const dishId = event.dataTransfer.getData('text/plain')
      const row = dishRows.find((candidate) => candidate.dataset.dishId === dishId)
      if (!row) return
      const title = row.querySelector('.planner-dish-copy strong')?.textContent?.trim() || 'Plato'
      addDishToSlot(target, { id: dishId, title })
    })
    target.querySelector('[data-use-slot]')?.addEventListener('click', () => addDishToSlot(target, selectedDish))
  })

  document.querySelectorAll('[data-calendar-day-button]').forEach((button) => {
    button.addEventListener('click', () => {
      const targetId = button.dataset.calendarDayButton
      document.querySelectorAll('[data-calendar-day-button]').forEach((tab) => {
        const active = tab === button
        tab.classList.toggle('is-active', active)
        tab.setAttribute('aria-selected', String(active))
      })
      document.querySelectorAll('[data-calendar-day]').forEach((day) => {
        day.classList.toggle('is-active', day.id === targetId)
      })
    })
  })
}

function setupRecipeIngredientEditor() {
  const form = document.querySelector('[data-dish-editor-form]')
  const list = document.querySelector('[data-recipe-ingredient-list]')
  const dropZone = document.querySelector('[data-recipe-drop-zone]')
  let catalogRows = [...document.querySelectorAll('[data-recipe-catalog-ingredient]')]
  if (!form || !list || !dropZone) return

  const catalogList = document.querySelector('[data-recipe-catalog-list]')
  const catalogEmpty = document.querySelector('[data-recipe-catalog-empty]')
  const empty = document.querySelector('[data-recipe-editor-empty]')
  const status = document.querySelector('[data-recipe-editor-status]')
  const search = document.querySelector('[data-recipe-ingredient-search]')
  const count = document.querySelector('[data-recipe-ingredient-count]')
  const noResults = document.querySelector('[data-recipe-ingredient-empty]')
  const loadForm = document.querySelector('[data-dish-editor-load-form]')
  const quickCreateForm = document.querySelector('[data-quick-ingredient-form]')
  const quickCreateStatus = document.querySelector('[data-quick-ingredient-status]')
  const quickCreateButton = document.querySelector('[data-quick-ingredient-submit]')
  let dirty = false
  let saving = false
  const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('es')
  let filterIngredients = () => {}

  const assignmentFor = (ingredientId) => [...list.querySelectorAll('[data-recipe-assignment]')]
    .find((row) => row.dataset.ingredientId === ingredientId)

  const updateCatalogState = () => {
    catalogRows.forEach((row) => {
      const assigned = Boolean(assignmentFor(row.dataset.ingredientId))
      row.classList.toggle('is-assigned', assigned)
      const addButton = row.querySelector('[data-add-recipe-ingredient]')
      const removeButton = row.querySelector('[data-remove-recipe-assignment]')
      if (addButton) addButton.hidden = assigned
      if (removeButton) removeButton.hidden = !assigned
    })
    if (empty) empty.hidden = list.children.length > 0
  }

  const removeIngredient = (ingredientId) => {
    const assignment = assignmentFor(ingredientId)
    if (!assignment) return
    const name = assignment.querySelector('.recipe-editor-ingredient strong')?.textContent || 'Ingrediente'
    assignment.remove()
    dirty = true
    updateCatalogState()
    if (status) status.textContent = `${name} se quitará de este plato al guardar los cambios.`
  }

  const addIngredient = (catalogRow) => {
    if (!catalogRow) return
    const ingredientId = catalogRow.dataset.ingredientId
    if (assignmentFor(ingredientId)) {
      if (status) status.textContent = `${catalogRow.dataset.ingredientName} ya está en este plato.`
      return
    }

    const row = document.createElement('li')
    row.className = 'recipe-editor-row'
    row.dataset.recipeAssignment = ''
    row.dataset.ingredientId = ingredientId

    const hiddenId = document.createElement('input')
    hiddenId.type = 'hidden'
    hiddenId.name = 'recipe_ingredient_id'
    hiddenId.value = ingredientId
    row.append(hiddenId)

    const copy = document.createElement('div')
    copy.className = 'recipe-editor-ingredient'
    const name = document.createElement('strong')
    name.textContent = catalogRow.dataset.ingredientName
    const unitLabel = document.createElement('small')
    unitLabel.textContent = `${catalogRow.dataset.baseUnit} · cantidad`
    copy.append(name, unitLabel)
    row.append(copy)

    const quantityId = `recipe-quantity-${ingredientId}`
    const label = document.createElement('label')
    label.className = 'sr-only'
    label.htmlFor = quantityId
    label.textContent = `Cantidad de ${catalogRow.dataset.ingredientName} en ${catalogRow.dataset.baseUnit}`
    row.append(label)

    const quantityField = document.createElement('div')
    quantityField.className = 'recipe-quantity-field'
    const quantityInput = document.createElement('input')
    quantityInput.id = quantityId
    quantityInput.name = `quantity_${ingredientId}`
    quantityInput.type = 'number'
    quantityInput.min = '0.001'
    quantityInput.step = '0.001'
    quantityInput.value = '1'
    quantityInput.required = true
    quantityField.append(quantityInput)
    const unit = document.createElement('span')
    unit.textContent = catalogRow.dataset.baseUnit
    quantityField.append(unit)
    row.append(quantityField)

    const removeButton = document.createElement('button')
    removeButton.className = 'icon-button recipe-remove-button'
    removeButton.type = 'button'
    removeButton.setAttribute('data-remove-recipe-ingredient', '')
    removeButton.setAttribute('aria-label', `Quitar ${catalogRow.dataset.ingredientName} del plato`)
    removeButton.title = 'Quitar del plato'
    removeButton.textContent = '×'
    row.append(removeButton)

    list.append(row)
    dirty = true
    updateCatalogState()
    if (status) status.textContent = `${catalogRow.dataset.ingredientName} añadido con cantidad 1 ${catalogRow.dataset.baseUnit}. Puedes cambiarla antes de guardar.`
  }

  const bindCatalogRow = (row) => {
    row.addEventListener('dragstart', (event) => {
      event.dataTransfer.effectAllowed = 'copy'
      event.dataTransfer.setData('text/plain', row.dataset.ingredientId)
      row.classList.add('is-dragging')
    })
    row.addEventListener('dragend', () => row.classList.remove('is-dragging'))
    row.querySelector('[data-add-recipe-ingredient]')?.addEventListener('click', () => addIngredient(row))
    row.querySelector('[data-remove-recipe-assignment]')?.addEventListener('click', () => removeIngredient(row.dataset.ingredientId))
    row.querySelector('[data-edit-recipe-ingredient]')?.addEventListener('click', () => {
      const ingredient = JSON.parse(row.dataset.ingredientRecord || '{}')
      fillIngredientForm(ingredient, 'update')
    })
    row.querySelector('[data-copy-recipe-ingredient]')?.addEventListener('click', () => {
      const ingredient = JSON.parse(row.dataset.ingredientRecord || '{}')
      fillIngredientForm(ingredient, 'copy')
    })
  }
  catalogRows.forEach(bindCatalogRow)

  const ingredientFormFields = [
    'name', 'category', 'base_unit', 'notes', 'calories_per_100g', 'protein_per_100g',
    'fat_per_100g', 'carbohydrates_per_100g', 'weight_per_unit_g', 'rating', 'price',
    'package_quantity', 'package_unit', 'preferred_supermarket_id', 'image_path',
  ]
  const fillIngredientForm = (ingredient, mode) => {
    if (!quickCreateForm) return
    quickCreateForm.reset()
    quickCreateForm.elements.namedItem('mode').value = mode
    quickCreateForm.elements.namedItem('ingredient_id').value = ingredient.id || ''
    ingredientFormFields.forEach((field) => {
      const input = quickCreateForm.elements.namedItem(field)
      if (input) input.value = ingredient[field] ?? (field === 'package_quantity' ? '1' : '')
    })
    const title = document.querySelector('[data-ingredient-editor-title]')
    if (title) title.textContent = mode === 'update' ? 'Editar ingrediente' : 'Copiar ingrediente'
    if (quickCreateButton) quickCreateButton.textContent = mode === 'update' ? 'Guardar cambios' : 'Crear copia y añadir'
    const cancelButton = document.querySelector('[data-cancel-ingredient-edit]')
    if (cancelButton) cancelButton.hidden = false
    if (quickCreateStatus) quickCreateStatus.textContent = mode === 'update'
      ? `Editando «${ingredient.name}». Los platos que lo usan tomarán sus nuevos datos nutricionales.`
      : `Copia de «${ingredient.name}». Cambia el nombre si hace falta y créala para añadirla al plato.`
    if (mode === 'copy') quickCreateForm.elements.namedItem('name').value = `Copia de ${ingredient.name}`
    quickCreateForm.scrollIntoView({ behavior: 'smooth', block: 'center' })
    quickCreateForm.elements.namedItem('name').focus({ preventScroll: true })
  }

  const resetIngredientForm = () => {
    if (!quickCreateForm) return
    quickCreateForm.reset()
    quickCreateForm.elements.namedItem('mode').value = 'create'
    quickCreateForm.elements.namedItem('ingredient_id').value = ''
    const title = document.querySelector('[data-ingredient-editor-title]')
    if (title) title.textContent = 'Crear ingrediente'
    if (quickCreateButton) quickCreateButton.textContent = 'Crear y añadir'
    const cancelButton = document.querySelector('[data-cancel-ingredient-edit]')
    if (cancelButton) cancelButton.hidden = true
    if (quickCreateStatus) quickCreateStatus.textContent = ''
  }

  const makeCatalogRow = (ingredient) => {
    const row = document.createElement('li')
    row.className = 'recipe-catalog-row'
    row.dataset.recipeCatalogIngredient = ''
    row.dataset.ingredientId = ingredient.id
    row.dataset.ingredientName = ingredient.name
    row.dataset.baseUnit = ingredient.base_unit
    row.dataset.searchText = `${ingredient.name} ${ingredient.category || ''}`
    row.dataset.ingredientRecord = JSON.stringify(ingredient)
    row.draggable = true

    const copy = document.createElement('div')
    copy.className = 'recipe-catalog-copy'
    const name = document.createElement('strong')
    name.textContent = ingredient.name
    const details = document.createElement('span')
    details.textContent = `${ingredient.category || 'Ingrediente'} · ${ingredient.base_unit}${ingredient.is_active === false ? ' · Inactivo' : ''}`
    copy.append(name, details)

    const actions = document.createElement('div')
    actions.className = 'recipe-catalog-actions'
    const addButton = document.createElement('button')
    addButton.className = 'text-action'
    addButton.type = 'button'
    addButton.dataset.addRecipeIngredient = ''
    addButton.textContent = 'Añadir'
    const removeButton = document.createElement('button')
    removeButton.className = 'text-action text-action-danger'
    removeButton.type = 'button'
    removeButton.dataset.removeRecipeAssignment = ''
    removeButton.textContent = 'Quitar'
    removeButton.hidden = true
    const editButton = document.createElement('button')
    editButton.className = 'text-action'
    editButton.type = 'button'
    editButton.dataset.editRecipeIngredient = ''
    editButton.textContent = 'Editar'
    const copyButton = document.createElement('button')
    copyButton.className = 'text-action'
    copyButton.type = 'button'
    copyButton.dataset.copyRecipeIngredient = ''
    copyButton.textContent = 'Copiar'
    actions.append(addButton, removeButton, editButton, copyButton)
    row.append(copy, actions)
    return row
  }

  const refreshCatalogRow = (row, ingredient) => {
    row.dataset.ingredientId = ingredient.id
    row.dataset.ingredientName = ingredient.name
    row.dataset.baseUnit = ingredient.base_unit
    row.dataset.searchText = `${ingredient.name} ${ingredient.category || ''}`
    row.dataset.ingredientRecord = JSON.stringify(ingredient)
    row.querySelector('.recipe-catalog-copy strong').textContent = ingredient.name
    row.querySelector('.recipe-catalog-copy span').textContent = `${ingredient.category || 'Ingrediente'} · ${ingredient.base_unit}${ingredient.is_active === false ? ' · Inactivo' : ''}`

    const assignment = assignmentFor(ingredient.id)
    if (assignment) {
      assignment.querySelector('.recipe-editor-ingredient strong').textContent = ingredient.name
      assignment.querySelector('.recipe-editor-ingredient small').textContent = `${ingredient.base_unit} · cantidad`
      assignment.querySelector('.recipe-quantity-field span').textContent = ingredient.base_unit
      const quantityLabel = assignment.querySelector('label.sr-only')
      if (quantityLabel) quantityLabel.textContent = `Cantidad de ${ingredient.name} en ${ingredient.base_unit}`
      const quantityInput = assignment.querySelector('input[type="number"]')
      if (quantityInput) quantityInput.setAttribute('aria-label', `Cantidad de ${ingredient.name} en ${ingredient.base_unit}`)
    }
  }

  document.querySelector('[data-cancel-ingredient-edit]')?.addEventListener('click', resetIngredientForm)

  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-remove-recipe-ingredient]')
    if (button) removeIngredient(button.closest('[data-recipe-assignment]').dataset.ingredientId)
  })
  form.addEventListener('input', () => { dirty = true })
  form.addEventListener('change', () => { dirty = true })
  form.addEventListener('submit', () => { saving = true })

  dropZone.addEventListener('dragover', (event) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
    dropZone.classList.add('is-drop-ready')
  })
  dropZone.addEventListener('dragleave', (event) => {
    if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove('is-drop-ready')
  })
  dropZone.addEventListener('drop', (event) => {
    event.preventDefault()
    dropZone.classList.remove('is-drop-ready')
    const ingredientId = event.dataTransfer.getData('text/plain')
    addIngredient(catalogRows.find((row) => row.dataset.ingredientId === ingredientId))
  })

  if (search) {
    filterIngredients = () => {
      const query = normalize(search.value.trim())
      let visible = 0
      catalogRows.forEach((row) => {
        const matches = !query || normalize(row.dataset.searchText || row.textContent).includes(query)
        row.hidden = !matches
        if (matches) visible += 1
      })
      if (count) count.textContent = query ? `${visible} de ${catalogRows.length} ingrediente(s)` : `${catalogRows.length} ingrediente(s)`
      if (noResults) noResults.hidden = visible > 0
    }
    search.addEventListener('input', filterIngredients)
    filterIngredients()
  }

  quickCreateForm?.addEventListener('submit', async (event) => {
    event.preventDefault()
    if (!quickCreateForm.reportValidity()) return

    const mode = quickCreateForm.elements.namedItem('mode').value
    const ingredientId = quickCreateForm.elements.namedItem('ingredient_id').value
    const originalRow = mode === 'update'
      ? catalogRows.find((row) => row.dataset.ingredientId === ingredientId)
      : null
    if (mode === 'update' && !originalRow) {
      if (quickCreateStatus) quickCreateStatus.textContent = 'No se encontró el ingrediente en la lista. Actualízala e inténtalo de nuevo.'
      return
    }
    const selectedBaseUnit = quickCreateForm.elements.namedItem('base_unit').value
    if (originalRow && assignmentFor(ingredientId) && selectedBaseUnit !== originalRow.dataset.baseUnit) {
      if (quickCreateStatus) quickCreateStatus.textContent = 'Quita primero el ingrediente del plato para cambiar su unidad base.'
      return
    }
    if (quickCreateButton) quickCreateButton.disabled = true
    if (quickCreateStatus) quickCreateStatus.textContent = mode === 'update' ? 'Guardando cambios…' : 'Guardando ingrediente…'
    try {
      const response = await fetch(quickCreateForm.action, {
        method: 'POST',
        body: new FormData(quickCreateForm),
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || 'No se pudo guardar el ingrediente.')
      const ingredient = result.ingredient
      let successMessage
      if (mode === 'update') {
        refreshCatalogRow(originalRow, ingredient)
        successMessage = `Cambios guardados. Las recetas con «${ingredient.name}» usarán estos nuevos datos nutricionales.`
      } else {
        const row = makeCatalogRow(ingredient)
        catalogRows.push(row)
        bindCatalogRow(row)
        updateCatalogState()
        if (catalogEmpty) catalogEmpty.hidden = true
        addIngredient(row)
        successMessage = `${ingredient.name} ${mode === 'copy' ? 'copiado' : 'creado'} y añadido al plato.`
      }
      catalogRows.sort((left, right) => left.dataset.ingredientName.localeCompare(right.dataset.ingredientName, 'es'))
      catalogRows.forEach((catalogRow) => catalogList?.append(catalogRow))
      resetIngredientForm()
      if (quickCreateStatus) quickCreateStatus.textContent = successMessage
      filterIngredients()
    } catch (error) {
      if (quickCreateStatus) quickCreateStatus.textContent = error.message
    } finally {
      if (quickCreateButton) quickCreateButton.disabled = false
    }
  })

  loadForm?.addEventListener('submit', (event) => {
    if (!dirty) return
    if (!window.confirm('Hay cambios sin guardar en el plato. ¿Descartarlos y cargar otro?')) event.preventDefault()
    else saving = true
  })
  window.addEventListener('beforeunload', (event) => {
    if (!dirty || saving) return
    event.preventDefault()
    event.returnValue = ''
  })
  updateCatalogState()
}

function setupActionConfirmations() {
  document.querySelectorAll('form[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault()
    })
  })
}

function loadPdfLibrary() {
  if (typeof window.jspdf?.jsPDF === 'function') return Promise.resolve(window.jspdf.jsPDF)
  if (window.pdfLibraryPromise) return window.pdfLibraryPromise

  window.pdfLibraryPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = 'https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js'
    script.async = true
    script.onload = () => {
      if (typeof window.jspdf?.jsPDF === 'function') resolve(window.jspdf.jsPDF)
      else reject(new Error('No se pudo cargar el generador de PDF.'))
    }
    script.onerror = () => reject(new Error('No se pudo cargar el generador de PDF. Comprueba tu conexión e inténtalo de nuevo.'))
    document.head.append(script)
  })
  return window.pdfLibraryPromise
}

function readReportData(id) {
  const element = document.getElementById(id)
  return element ? JSON.parse(element.textContent) : []
}

function formatReportDate(date) {
  return new Intl.DateTimeFormat('es-ES', { day: '2-digit', month: '2-digit', year: 'numeric' }).format(date)
}

function generatePdfReport(reportType, button) {
  button.disabled = true
  loadPdfLibrary().then((JsPDF) => {
    const isMenu = reportType === 'menu'
    const rows = readReportData(isMenu ? 'menu-report-data' : 'shopping-report-data')
    const title = isMenu ? 'Informe del menú semanal' : 'Lista de la compra'
    const columns = isMenu
      ? [{ label: 'FECHA', width: 25 }, { label: 'COMIDA', width: 29 }, { label: 'PLATO', width: 101 }, { label: 'RACIONES', width: 27 }]
      : [{ label: 'INGREDIENTE', width: 43 }, { label: 'CANTIDAD', width: 24 }, { label: 'COSTE', width: 22 }, { label: 'MENÚS', width: 45 }, { label: 'SUPERMERCADO', width: 34 }, { label: 'ESTADO', width: 14 }]
    const doc = new JsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' })
    const pageWidth = doc.internal.pageSize.getWidth()
    const pageHeight = doc.internal.pageSize.getHeight()
    const margin = 14
    const contentWidth = pageWidth - margin * 2
    const navy = [15, 23, 42]
    const teal = [13, 148, 136]
    const slate = [100, 116, 139]
    const light = [241, 245, 249]
    const border = [226, 232, 240]
    const generatedAt = new Date()
    const generatedLabel = new Intl.DateTimeFormat('es-ES', {
      day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Madrid',
    }).format(generatedAt)
    let cursorY = 29

    const drawPageHeader = () => {
      doc.setFillColor(...navy)
      doc.rect(0, 0, pageWidth, 22, 'F')
      doc.setFillColor(...teal)
      doc.rect(0, 21, pageWidth, 1, 'F')
      doc.setTextColor(255, 255, 255)
      doc.setFont('helvetica', 'bold')
      doc.setFontSize(13)
      doc.text(title, margin, 10)
      doc.setFont('helvetica', 'normal')
      doc.setFontSize(8)
      doc.text(`DailyMealsApp · Generado ${generatedLabel}`, pageWidth - margin, 10, { align: 'right' })
    }
    const addPage = () => {
      doc.addPage()
      drawPageHeader()
      cursorY = 29
    }
    const drawTableHeader = () => {
      doc.setFillColor(...navy)
      doc.rect(margin, cursorY, contentWidth, 9, 'F')
      doc.setFont('helvetica', 'bold')
      doc.setFontSize(6.5)
      doc.setTextColor(255, 255, 255)
      let x = margin
      columns.forEach((column) => {
        doc.text(column.label, x + 2, cursorY + 5.7)
        x += column.width
      })
      cursorY += 9
    }

    drawPageHeader()
    doc.setFont('helvetica', 'normal')
    doc.setFontSize(8)
    doc.setTextColor(...slate)
    doc.text(isMenu ? `${rows.length} platos planificados` : `${rows.length} productos · lista filtrada`, margin, cursorY)
    cursorY += 7
    drawTableHeader()

    if (!rows.length) {
      doc.setFontSize(9)
      doc.setTextColor(...slate)
      doc.text(isMenu ? 'No hay platos en el menú.' : 'La lista no contiene productos.', margin + 2, cursorY + 7)
    } else {
      rows.forEach((row, rowIndex) => {
        const values = isMenu
          ? [formatReportDate(new Date(`${row.date}T12:00:00`)), row.meal, row.dish, row.servings]
          : [row.name, row.quantity, row.cost, row.menus, row.store, row.checked ? 'Comprado' : 'Pendiente']
        const cells = values.map((value, index) => doc.splitTextToSize(String(value || '—'), columns[index].width - 4))
        const lineCount = cells.reduce((max, lines) => Math.max(max, lines.length), 1)
        const rowHeight = Math.max(8, lineCount * 3.5 + 4)
        if (cursorY + rowHeight > pageHeight - 14) {
          addPage()
          drawTableHeader()
        }
        if (rowIndex % 2 === 0) {
          doc.setFillColor(...light)
          doc.rect(margin, cursorY, contentWidth, rowHeight, 'F')
        }
        doc.setDrawColor(...border)
        doc.line(margin, cursorY + rowHeight, margin + contentWidth, cursorY + rowHeight)
        let x = margin
        cells.forEach((lines, index) => {
          doc.setFont('helvetica', 'normal')
          doc.setFontSize(7)
          doc.setTextColor(51, 65, 85)
          doc.text(lines, x + 2, cursorY + 4.2)
          x += columns[index].width
        })
        cursorY += rowHeight
      })
    }

    const pageCount = doc.internal.getNumberOfPages()
    for (let page = 1; page <= pageCount; page += 1) {
      doc.setPage(page)
      doc.setFont('helvetica', 'normal')
      doc.setFontSize(7)
      doc.setTextColor(...slate)
      doc.text(`DailyMealsApp · Página ${page} de ${pageCount}`, pageWidth / 2, pageHeight - 6, { align: 'center' })
    }
    const dateForFilename = generatedAt.toLocaleDateString('sv-SE', { timeZone: 'Europe/Madrid' })
    doc.save(`${isMenu ? 'Informe_Menu' : 'Lista_Compra'}_${dateForFilename}.pdf`)
  }).catch((error) => {
    window.pdfLibraryPromise = null
    window.alert(error.message || 'No se pudo generar el PDF.')
  }).finally(() => {
    button.disabled = false
  })
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard?.writeText && window.isSecureContext) {
    await navigator.clipboard.writeText(text)
    return
  }
  const temporary = document.createElement('textarea')
  temporary.value = text
  temporary.setAttribute('readonly', '')
  temporary.style.position = 'fixed'
  temporary.style.opacity = '0'
  document.body.append(temporary)
  temporary.select()
  const copied = document.execCommand('copy')
  temporary.remove()
  if (!copied) throw new Error('No se pudo copiar la lista al portapapeles.')
}

function setupReportActions() {
  document.querySelectorAll('[data-pdf-report]').forEach((button) => {
    button.addEventListener('click', () => generatePdfReport(button.dataset.pdfReport, button))
  })

  const shareButton = document.querySelector('[data-share-shopping]')
  if (!shareButton) return
  shareButton.addEventListener('click', async () => {
    const ingredients = readReportData('shopping-share-data')
    const feedback = document.querySelector('[data-share-feedback]')
    if (!ingredients.length) {
      if (feedback) feedback.textContent = 'No hay ingredientes en la lista para compartir.'
      return
    }
    const text = ingredients.map((name) => `• ${name}`).join('\n')
    const whatsappWindow = window.open('about:blank', '_blank')
    try {
      await copyTextToClipboard(text)
      if (feedback) feedback.textContent = whatsappWindow
        ? 'Lista copiada. Se ha abierto WhatsApp para compartirla.'
        : 'Lista copiada. Abre WhatsApp y pégala en el chat que quieras.'
    } catch (error) {
      if (feedback) feedback.textContent = `${error.message} Puedes copiarla desde el cuadro de WhatsApp.`
    }
    if (whatsappWindow) whatsappWindow.location.href = `https://wa.me/?text=${encodeURIComponent(text)}`
  })
}

document.addEventListener('DOMContentLoaded', () => {
  observeImages()
  document.querySelectorAll('details[data-recipe-url]').forEach(loadRecipeOnOpen)
  setupAdminLiveSearch()
  setupPlannerDishSearch()
  setupWeeklyMenuPlanner()
  setupRecipeIngredientEditor()
  setupActionConfirmations()
  setupReportActions()
})
