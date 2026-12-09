import { ref } from 'vue';

/** Require a short, same-overlay primary-pointer click before dismissing a custom backdrop. */
export function useBackdropDismiss(onDismiss: () => void, threshold = 5) {
  const gesture = ref<{ id: number; x: number; y: number; moved: boolean } | null>(null);
  function onPointerDown(event: PointerEvent) {
    gesture.value = event.button === 0 && event.target === event.currentTarget
      ? { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false }
      : null;
  }
  function onPointerMove(event: PointerEvent) {
    const current = gesture.value;
    if (current && current.id === event.pointerId && Math.hypot(event.clientX - current.x, event.clientY - current.y) > threshold) current.moved = true;
  }
  function onPointerUp(event: PointerEvent) {
    const current = gesture.value;
    const dismiss = !!current && current.id === event.pointerId && event.button === 0 &&
      event.target === event.currentTarget && !current.moved &&
      Math.hypot(event.clientX - current.x, event.clientY - current.y) <= threshold;
    gesture.value = null;
    if (dismiss) onDismiss();
  }
  function onPointerCancel() { gesture.value = null; }
  return { onPointerDown, onPointerMove, onPointerUp, onPointerCancel };
}
