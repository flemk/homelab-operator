/**
 * Rack layout editor: drag & drop and up/down buttons for devices in a rack.
 *
 * Positions are rack units (U) counted from the bottom (U1). Items are
 * {id, position_u, height_u}; position_u is the bottom-most occupied slot.
 * The compute* functions return the changed positions as {id: position_u},
 * or null when the move is not possible or changes nothing.
 */

function topU(item) {
    return item.position_u + item.height_u - 1;
}

function itemAt(items, u, excludeId) {
    return items.find(it => it.id !== excludeId && it.position_u <= u && u <= topU(it)) || null;
}

function fits(items, itemId, position, height, rackHeight) {
    if (position < 1 || position + height - 1 > rackHeight) return false;
    for (let u = position; u < position + height; u++) {
        if (itemAt(items, u, itemId)) return false;
    }
    return true;
}

/**
 * Moves item itemId so that its top edge is at targetTopU. Dropping onto
 * another device of the same height swaps the two.
 */
function computeDrop(items, itemId, targetTopU, rackHeight) {
    const item = items.find(it => it.id === itemId);
    if (!item) return null;

    const occupant = itemAt(items, targetTopU, itemId);
    if (occupant && occupant.height_u === item.height_u) {
        return { [item.id]: occupant.position_u, [occupant.id]: item.position_u };
    }

    const position = targetTopU - item.height_u + 1;
    if (position === item.position_u) return null;
    if (!fits(items, itemId, position, item.height_u, rackHeight)) return null;
    return { [item.id]: position };
}

/**
 * Moves item itemId one slot up (direction +1) or down (-1). If the next
 * slot is taken, the item swaps places with the device directly next to it.
 */
function computeStep(items, itemId, direction, rackHeight) {
    const item = items.find(it => it.id === itemId);
    if (!item) return null;

    if (direction > 0) {
        const above = topU(item) + 1;
        if (above > rackHeight) return null;
        const neighbour = itemAt(items, above, itemId);
        if (!neighbour) return { [item.id]: item.position_u + 1 };
        return { [neighbour.id]: item.position_u, [item.id]: item.position_u + neighbour.height_u };
    }

    const below = item.position_u - 1;
    if (below < 1) return null;
    const neighbour = itemAt(items, below, itemId);
    if (!neighbour) return { [item.id]: item.position_u - 1 };
    return { [item.id]: neighbour.position_u, [neighbour.id]: neighbour.position_u + item.height_u };
}

/**
 * Wires the editor to a .rack-frame element rendered with editable=True.
 * Every successful move is saved immediately and the page reloads.
 */
function initRackEditor(frame, saveUrl) {
    const rackHeight = parseInt(frame.dataset.heightU, 10);
    const errorBox = document.getElementById('rack-error');
    const csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
    const slots = Array.from(frame.querySelectorAll('.rack-slot'));
    const items = Array.from(frame.querySelectorAll('.rack-item')).map(el => ({
        id: parseInt(el.dataset.itemId, 10),
        position_u: parseInt(el.dataset.positionU, 10),
        height_u: parseInt(el.dataset.heightU, 10),
        el: el,
    }));
    let drag = null;  // {item, grabOffset}

    function showError(message) {
        if (!errorBox) return;
        errorBox.textContent = message;
        errorBox.classList.remove('hidden');
    }

    function slotAt(clientY) {
        for (const slot of slots) {
            const rect = slot.getBoundingClientRect();
            if (clientY >= rect.top && clientY < rect.bottom) return parseInt(slot.dataset.u, 10);
        }
        const first = slots[0].getBoundingClientRect();
        return clientY < first.top ? rackHeight : 1;
    }

    function clearHighlights() {
        frame.querySelectorAll('.drop-ok, .drop-bad').forEach(el => el.classList.remove('drop-ok', 'drop-bad'));
    }

    function highlight(changes, targetTopU) {
        clearHighlights();
        if (!drag) return;
        if (changes && Object.keys(changes).length === 2 && changes[drag.item.id] !== undefined) {
            const other = items.find(it => it.id !== drag.item.id && changes[it.id] !== undefined);
            if (other && other.height_u === drag.item.height_u) {
                other.el.classList.add('drop-ok');
                return;
            }
        }
        const cls = changes ? 'drop-ok' : 'drop-bad';
        const bottom = targetTopU - drag.item.height_u + 1;
        slots.forEach(slot => {
            const u = parseInt(slot.dataset.u, 10);
            if (u >= bottom && u <= targetTopU) slot.classList.add(cls);
        });
    }

    async function save(changes) {
        const layout = items.map(it => ({
            id: it.id,
            position_u: changes[it.id] !== undefined ? changes[it.id] : it.position_u,
        }));
        try {
            const response = await fetch(saveUrl, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfInput ? csrfInput.value : '' },
                body: JSON.stringify({ items: layout }),
            });
            const result = await response.json();
            if (result.ok) {
                window.location.reload();
            } else {
                showError(result.error || 'The layout could not be saved.');
            }
        } catch (error) {
            showError('The layout could not be saved: ' + error);
        }
    }

    items.forEach(item => {
        item.el.addEventListener('dragstart', event => {
            drag = { item: item, grabOffset: topU(item) - slotAt(event.clientY) };
            event.dataTransfer.effectAllowed = 'move';
            event.dataTransfer.setData('text/plain', String(item.id));
            item.el.classList.add('dragging');
        });
        item.el.addEventListener('dragend', () => {
            item.el.classList.remove('dragging');
            clearHighlights();
            drag = null;
        });

        const up = item.el.querySelector('.rack-up');
        const down = item.el.querySelector('.rack-down');
        [[up, 1], [down, -1]].forEach(([button, direction]) => {
            if (!button) return;
            button.addEventListener('click', event => {
                event.preventDefault();
                const changes = computeStep(items, item.id, direction, rackHeight);
                if (changes) save(changes);
                else showError('This device is already at the ' + (direction > 0 ? 'top' : 'bottom') + ' of the rack.');
            });
        });
    });

    frame.addEventListener('dragover', event => {
        if (!drag) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'move';
        const targetTopU = slotAt(event.clientY) + drag.grabOffset;
        highlight(computeDrop(items, drag.item.id, targetTopU, rackHeight), targetTopU);
    });

    frame.addEventListener('dragleave', event => {
        if (!frame.contains(event.relatedTarget)) clearHighlights();
    });

    frame.addEventListener('drop', event => {
        if (!drag) return;
        event.preventDefault();
        const targetTopU = slotAt(event.clientY) + drag.grabOffset;
        const changes = computeDrop(items, drag.item.id, targetTopU, rackHeight);
        const moved = drag.item;
        clearHighlights();
        drag = null;
        if (changes) save(changes);
        else if (targetTopU !== topU(moved)) showError('The device does not fit there.');
    });
}

if (typeof module !== 'undefined') {
    module.exports = { computeDrop, computeStep };
}
