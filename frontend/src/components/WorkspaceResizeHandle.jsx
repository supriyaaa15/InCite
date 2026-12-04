import { useEffect, useRef } from "react";

export default function WorkspaceResizeHandle({ side, controls, width, min, max, dragging, onDragChange, onResize }) {
  const start = useRef(null);
  const direction = side === "navigation" ? 1 : -1;
  useEffect(() => () => {
    if (start.current) onDragChange(null);
  }, [onDragChange]);

  function finish(event) {
    if (start.current?.id !== event.pointerId) return;
    start.current = null;
    onDragChange(null);
  }

  return (
    <div className={`research-resizer research-resizer--${side}`} role="separator" tabIndex={0}
      aria-orientation="vertical" aria-controls={controls}
      aria-label={side === "navigation" ? "Resize workspace navigation" : "Resize sources"}
      aria-valuenow={width} aria-valuemin={min} aria-valuemax={max} aria-valuetext={`${width} pixels`}
      data-dragging={dragging}
      onPointerDown={(event) => {
        if (!event.isPrimary || event.button !== 0) return;
        event.preventDefault();
        event.currentTarget.focus({ preventScroll: true });
        event.currentTarget.setPointerCapture(event.pointerId);
        start.current = { id: event.pointerId, x: event.clientX, width };
        onDragChange(side);
      }}
      onPointerMove={(event) => {
        const original = start.current;
        if (original?.id === event.pointerId) onResize(original.width + direction * (event.clientX - original.x));
      }}
      onPointerUp={finish}
      onPointerCancel={finish}
      onLostPointerCapture={finish}
      onKeyDown={(event) => {
        const step = event.shiftKey ? 48 : 16;
        const widths = {
          ArrowLeft: width - direction * step,
          ArrowRight: width + direction * step,
          Home: min,
          End: max,
        };
        if (!Object.prototype.hasOwnProperty.call(widths, event.key)) return;
        event.preventDefault();
        onResize(widths[event.key]);
      }}
    />
  );
}
