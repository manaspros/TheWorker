import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const webAddress = (url: string | undefined) => (url && /^https?:\/\//i.test(url) ? url : null);

/* Agent text is untrusted: no raw HTML (react-markdown's default), no images fetched from
   anywhere, and only http(s) links, each showing the host it leads to. */
const components: Components = {
  a({ href, children }) {
    const url = webAddress(href);
    if (!url) return <span>{children}</span>;
    return (
      <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="outside">
        {children}
        <span className="outside-host"> (opens {new URL(url).host})</span>
      </a>
    );
  },
  img({ alt, src }) {
    const url = webAddress(typeof src === "string" ? src : undefined);
    return (
      <span className="no-image">
        Image not loaded{alt ? `: ${alt}` : ""}
        {url ? ` (${new URL(url).host})` : ""}
      </span>
    );
  },
  table({ children }) {
    return (
      <div className="scroll" tabIndex={0} role="region" aria-label="Table">
        <table>{children}</table>
      </div>
    );
  },
  pre({ children }) {
    return <pre tabIndex={0}>{children}</pre>;
  },
  h1: ({ children }) => <h3>{children}</h3>,
  h2: ({ children }) => <h3>{children}</h3>,
};

export function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
}
