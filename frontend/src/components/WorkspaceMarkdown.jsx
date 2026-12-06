import ReactMarkdown from "react-markdown";

// React Markdown uses CommonMark. Recognize standalone pipe tables here
// and hand their cells back to the existing parser for inline Markdown.
function splitTableRow(line) {
  const cells = [""];
  let separators = 0;
  for (let index = 0; index < line.length; index += 1) {
    const character = line[index];
    if (character === "\\" && index + 1 < line.length) {
      const next = line[++index];
      cells[cells.length - 1] += next === "|" ? "|" : character + next;
    } else if (character === "|") {
      cells.push("");
      separators += 1;
    } else {
      cells[cells.length - 1] += character;
    }
  }
  if (!separators) return [];
  if (line.startsWith("|")) cells.shift();
  if (cells[cells.length - 1] === "") cells.pop();
  return cells.map((cell) => cell.trim());
}

function remarkWorkspaceTables() {
  const parser = this;
  return (tree, file) => {
    const source = String(file);
    tree.children = tree.children.map((node) => {
      if (node.type !== "paragraph" || !node.position) return node;
      const { start, end } = node.position;
      const rows = source.slice(start.offset, end.offset).split(/\r?\n/).map((line) => splitTableRow(line.trim()));
      const [header, separators, ...body] = rows;
      if (!separators || !header.length || separators.length !== header.length
          || !separators.every((cell) => /^:?-{3,}:?$/.test(cell))
          || !body.every((row) => row.length === header.length)) return node;

      return {
        type: "table",
        align: separators.map((cell) => {
          if (cell.endsWith(":")) return cell.startsWith(":") ? "center" : "right";
          return cell.startsWith(":") ? "left" : null;
        }),
        children: [header, ...body].map((row) => ({
          type: "tableRow",
          children: row.map((cell) => {
            const [inline] = parser.parse(cell).children;
            return {
              type: "tableCell",
              children: inline?.type === "paragraph" ? inline.children : [{ type: "text", value: cell }],
            };
          }),
        })),
      };
    });
  };
}

function remarkOmitAnswerLabel() {
  return (tree) => {
    const [first] = tree.children;
    if (tree.children.length < 2 || !["heading", "paragraph"].includes(first.type)) return;
    const [start, suffix] = first.children;
    if (suffix && (first.children.length !== 2 || suffix.type !== "text" || suffix.value.trim() !== ":")) return;
    const label = start?.type === "strong" && start.children.length === 1
      ? start.children[0]
      : first.type === "heading" ? start : undefined;
    if (label?.type === "text" && ["answer", "answer:"].includes(label.value.trim().toLowerCase())) {
      tree.children.shift();
    }
  };
}

const components = {
  table({ node, ...props }) {
    return (
      <div className="research-table-scroll" tabIndex={0} role="region" aria-label="Scrollable table">
        <table {...props} />
      </div>
    );
  },
  pre({ node, ...props }) {
    return <pre {...props} tabIndex={0} aria-label="Code block" />;
  },
};

export default function WorkspaceMarkdown({ children, omitAnswerLabel = false }) {
  return (
    <ReactMarkdown remarkPlugins={omitAnswerLabel ? [remarkOmitAnswerLabel, remarkWorkspaceTables] : [remarkWorkspaceTables]}
      components={components}>
      {children}
    </ReactMarkdown>
  );
}
