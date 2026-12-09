// Phase 2 layout data helpers. Positions are world-space millimetres.
export const DEFAULT_CONTAINER_GAP = 1500;
export function bounds(c) {
    const { x, y, z } = c.origin;
    return { min: [x, y, z], max: [x + c.l, y + c.h, z + c.w] };
}
export function cargoRelation(cargo, container) {
    const b = bounds(container), p = [cargo.px, cargo.py, cargo.pz], s = [cargo.sx, cargo.sy, cargo.sz];
    const intersects = p.every((v, i) => v < b.max[i] && v + s[i] > b.min[i]);
    const inside = p.every((v, i) => v >= b.min[i] && v + s[i] <= b.max[i]);
    return { intersects, inside };
}
export function getContainerById(layout, id) { return layout.containers.find(c => c.id === id) || null; }
export function getContainerCargos(layout, id) { return layout.cargos.filter(c => c.containerId === id); }
export function getUnassignedCargos(layout) { return layout.cargos.filter(c => c.containerId === null); }
// Display numbers follow fixed world-space order; IDs and positions remain untouched.
export function renumberContainers(containers) {
    const ordered = [...containers].sort((a, b) => b.origin.z - a.origin.z || a.id.localeCompare(b.id));
    // Older v4 data did not record whether a name was edited; preserve it.
    for (const c of containers) if (typeof c.autoName !== 'boolean') c.autoName = false;
    ordered.forEach((c, index) => {
        c.no = index + 1;
        if (c.autoName) c.name = `${c.no}号柜`;
    });
    return ordered;
}
export function resolveCargoContainer(cargo, containers) {
    const previous = containers.find(c => c.id === cargo.containerId);
    const inside = containers.filter(c => cargoRelation(cargo, c).inside);
    if (inside.length === 1) return { containerId: inside[0].id, ambiguous: false };
    if (previous && cargoRelation(cargo, previous).intersects) return { containerId: previous.id, ambiguous: false };
    const intersecting = containers.filter(c => cargoRelation(cargo, c).intersects);
    return { containerId: null, ambiguous: intersecting.length > 1 || inside.length > 1 };
}
export function normalizeLayoutData(data, makeId) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.cargos)) throw new Error('方案数据格式不合法');
    const version = data.version ?? 2;
    if (![2, 3, 4].includes(version)) throw new Error('不支持的方案版本');
    const legacy = version < 4;
    if (legacy && !data.container) throw new Error('缺少货柜数据');
    const containers = legacy ? [{ ...data.container, id: makeId(), no: 1, model: data.container.name,
        name: '1号柜', autoName: true, origin: { x: 0, y: 0, z: 0 } }] : data.containers?.map(c => ({ ...c, origin: { ...c.origin } }));
    if (!Array.isArray(containers) || !containers.length) throw new Error('方案必须包含货柜');
    const ids = new Set(), numbers = new Set();
    for (const c of containers) {
        if (typeof c.id !== 'string' || !c.id || ids.has(c.id) || !Number.isSafeInteger(c.no) || c.no < 1 || numbers.has(c.no) ||
            !c.origin || !['x','y','z'].every(k => Number.isFinite(c.origin[k])) ||
            !['l','w','h'].every(k => Number.isFinite(c[k]) && c[k] > 0)) throw new Error('货柜身份或尺寸无效');
        ids.add(c.id); numbers.add(c.no);
    }
    for (let i = 0; i < containers.length; i++) {
        for (let j = i + 1; j < containers.length; j++) {
            const a = bounds(containers[i]), b = bounds(containers[j]);
            if (a.min.every((v, axis) => v < b.max[axis] && a.max[axis] > b.min[axis])) throw new Error('货柜之间不能重叠');
        }
    }
    const cargos = data.cargos.map(c => {
        const copy = { ...c };
        if (!['px','py','pz','sx','sy','sz'].every(k => Number.isFinite(copy[k])) ||
            !['sx','sy','sz'].every(k => copy[k] > 0)) throw new Error('货物坐标或尺寸无效');
        if (legacy) copy.containerId = cargoRelation(copy, containers[0]).intersects ? containers[0].id : null;
        else if (copy.containerId !== null && !ids.has(copy.containerId)) throw new Error('货物所属货柜无效');
        return copy;
    });
    const gap = data.containerGap ?? DEFAULT_CONTAINER_GAP;
    if (!Number.isFinite(gap) || gap < 0) throw new Error('货柜间距无效');
    if (data.nextContainerNo !== undefined && (!Number.isSafeInteger(data.nextContainerNo) || data.nextContainerNo < 1)) throw new Error('货柜编号计数无效');
    return { ...data, version: 4, containers, cargos, containerGap: gap };
}
export function arrangement(containers, gap) {
    let near = 0;
    return containers.map((c, i) => {
        const z = i === 0 ? 0 : near - gap - c.w;
        near = z;
        return { ...c, origin: { x: 0, y: 0, z } };
    });
}
export function translateContainerWithCargos(layout, id, origin) {
    const c = layout.containers.find(c => c.id === id);
    if (!c) throw new Error('货柜不存在');
    const delta = { x: origin.x - c.origin.x, y: origin.y - c.origin.y, z: origin.z - c.origin.z };
    c.origin = { ...origin };
    for (const cargo of layout.cargos) if (cargo.containerId === id) {
        cargo.px += delta.x; cargo.py += delta.y; cargo.pz += delta.z;
    }
}
// Plan one step into a gap, beyond the ends, or swap only the adjacent pair.
export function planContainerStep(layout, id, direction) {
    if (direction !== -1 && direction !== 1) return null; // -1 far, +1 near
    const ordered = [...layout.containers].sort((a, b) => b.origin.z - a.origin.z || a.id.localeCompare(b.id));
    const index = ordered.findIndex(c => c.id === id);
    const otherIndex = index + (direction < 0 ? 1 : -1);
    if (index < 0) return null;
    const current = ordered[index], gap = layout.containerGap;
    if (otherIndex < 0 || otherIndex >= ordered.length) {
        return [{ id: current.id, origin: { ...current.origin, z: current.origin.z + direction * (current.w + gap) } }];
    }
    const other = ordered[otherIndex];
    const near = index < otherIndex ? current : other;
    const far = index < otherIndex ? other : current;
    const space = near.origin.z - (far.origin.z + far.w);
    const changes = new Map();
    if (space + 1e-7 >= current.w + 2 * gap) {
        changes.set(current.id, current.origin.z + direction * (current.w + gap));
    } else {
        changes.set(far.id, near.origin.z + near.w - far.w);
        changes.set(near.id, far.origin.z);
    }
    for (let i = 0; i < ordered.length; i++) for (let j = i + 1; j < ordered.length; j++) {
        const a = ordered[i], b = ordered[j];
        if (!changes.has(a.id) && !changes.has(b.id)) continue;
        const az = changes.get(a.id) ?? a.origin.z, bz = changes.get(b.id) ?? b.origin.z;
        const separation = Math.max(az - (bz + b.w), bz - (az + a.w));
        if (separation < gap - 1e-7) return null;
    }
    return [...changes].map(([containerId, z]) => ({ id: containerId, origin: { ...getContainerById(layout, containerId).origin, z } }));
}
export function moveContainerStep(layout, id, direction) {
    const changes = planContainerStep(layout, id, direction);
    if (!changes) return false;
    changes.forEach(c => translateContainerWithCargos(layout, c.id, c.origin));
    layout.containers.sort((a,b) => b.origin.z - a.origin.z || a.id.localeCompare(b.id));
    return true;
}
export function rearrange(layout, order) {
    if (order.length !== layout.containers.length || new Set(order).size !== order.length) throw new Error('货柜顺序无效');
    const existing = new Map(layout.containers.map(c => [c.id, c]));
    const ordered = order.map(id => { const c = existing.get(id); if (!c) throw new Error('货柜不存在'); return c; });
    const targets = arrangement(ordered, layout.containerGap);
    targets.forEach(c => translateContainerWithCargos(layout, c.id, c.origin));
    layout.containers = ordered;
}
export function addContainer(layout, container) {
    if (layout.containers.some(c => c.id === container.id || c.no === container.no)) throw new Error('货柜身份重复');
    const sorted = [...layout.containers].sort((a,b) => b.origin.z - a.origin.z);
    let z = 0, insert = 0;
    if (sorted.length) {
        z = Math.min(...sorted.map(c => c.origin.z)) - layout.containerGap - container.w;
        insert = sorted.length;
        for (let i = 0; i < sorted.length - 1; i++) {
            const near = sorted[i], far = sorted[i + 1];
            if (near.origin.z - (far.origin.z + far.w) >= container.w + 2 * layout.containerGap) {
                z = near.origin.z - layout.containerGap - container.w; insert = i + 1; break;
            }
        }
    }
    const created = { ...container, origin: { x: 0, y: 0, z } };
    sorted.splice(insert, 0, created); layout.containers = sorted;
    for (const cargo of layout.cargos) {
        if (cargo.containerId != null || !cargoRelation(cargo, created).intersects) continue;
        const overlapping = layout.containers.filter(c => cargoRelation(cargo, c).intersects);
        if (overlapping.length === 1) cargo.containerId = created.id;
    }
    return created;
}
export function deleteContainer(layout, id) {
    if (!layout.containers.some(c => c.id === id)) throw new Error('货柜不存在');
    layout.containers = layout.containers.filter(c => c.id !== id);
    for (const cargo of layout.cargos) if (cargo.containerId === id) cargo.containerId = null;
}
export function resizeContainer(layout, id, changes) {
    const current = getContainerById(layout, id);
    if (!current) throw new Error('货柜不存在');
    const next = { ...current, ...changes, id: current.id, no: current.no, origin: { ...current.origin } };
    if (!['l','w','h'].every(k => Number.isFinite(next[k]) && next[k] > 0)) throw new Error('货柜尺寸无效');
    const box = bounds(next);
    for (const other of layout.containers) {
        if (other.id === id) continue;
        const ob = bounds(other);
        if (box.min.every((v, i) => v < ob.max[i] && box.max[i] > ob.min[i])) throw new Error('货柜之间不能重叠');
    }
    Object.assign(current, next);
    for (const cargo of layout.cargos) {
        if (cargo.containerId === id) {
            cargo.containerId = resolveCargoContainer(cargo, layout.containers).containerId;
        } else if (cargo.containerId === null && cargoRelation(cargo, current).intersects &&
                   layout.containers.filter(c => cargoRelation(cargo, c).intersects).length === 1) {
            cargo.containerId = id;
        }
    }
}
