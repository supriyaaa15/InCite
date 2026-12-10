import { useEffect, useId, useRef } from "react";

export default function ResourceActions({ label, className, open, onOpenChange, disabled, items }) {
  const panelId = useId();
  const actions = useRef(null);
  const trigger = useRef(null);

  useEffect(() => {
    if (!open) return;
    function dismissOutside(event) {
      if (!actions.current?.contains(event.target)) onOpenChange(false);
    }
    document.addEventListener("pointerdown", dismissOutside);
    return () => document.removeEventListener("pointerdown", dismissOutside);
  }, [open, onOpenChange]);

  function dismissWithKeyboard(event) {
    if (event.key !== "Escape" || !open) return;
    event.preventDefault();
    event.stopPropagation();
    onOpenChange(false);
    trigger.current?.focus();
  }

  return (
    <div className={className} ref={actions} onKeyDown={dismissWithKeyboard}
      onBlur={(event) => {
        if (open && !event.currentTarget.contains(event.relatedTarget)) onOpenChange(false);
      }}>
      <button ref={trigger} className="ui-button ui-icon-button" type="button" disabled={disabled}
        aria-label={label} aria-expanded={open} aria-controls={panelId}
        onClick={() => onOpenChange(!open)}>
        <span aria-hidden="true"><span className="collection-more-icon" /></span>
      </button>
      <div className="library-action-panel" id={panelId} hidden={!open}>
        {items.map(({ text, action, destructive }) => (
          <button type="button" key={text} data-destructive={destructive || undefined}
            onClick={() => {
              onOpenChange(false);
              action(trigger.current);
            }}>{text}</button>
        ))}
      </div>
    </div>
  );
}
