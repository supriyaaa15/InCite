import { useId } from "react";
import { useTheme } from "../context/ThemeContext";

export default function ThemeSelector() {
  const id = useId();
  const { preference, setPreference } = useTheme();

  return (
    <div className="theme-selector">
      <label htmlFor={id}>Appearance</label>
      <select id={id} value={preference} onChange={(event) => setPreference(event.target.value)}>
        <option value="system">Follow system</option>
        <option value="light">Light</option>
        <option value="dark">Dark</option>
      </select>
    </div>
  );
}
