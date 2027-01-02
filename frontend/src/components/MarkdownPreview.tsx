import Markdown from 'react-markdown'
import gfm from 'remark-gfm'
import sanitize from 'rehype-sanitize'

export function MarkdownPreview({ source }: { source: string }) {
  return (
    <div className="min-w-0 space-y-4 text-base leading-8 wrap-anywhere text-slate-200
      [&_a]:text-indigo-300 [&_a]:underline [&_a]:underline-offset-4 [&_a:focus-visible]:outline-indigo-300
      [&_blockquote]:border-l-2 [&_blockquote]:border-indigo-400 [&_blockquote]:pl-4
      [&_code]:rounded [&_code]:bg-slate-950 [&_code]:px-1 [&_code]:font-mono [&_code]:text-sm
      [&_h1]:mt-7 [&_h1]:text-2xl [&_h1]:font-bold [&_h2]:mt-6 [&_h2]:text-xl [&_h2]:font-semibold
      [&_h3]:mt-5 [&_h3]:text-lg [&_h3]:font-semibold [&_h4]:font-semibold [&_h5]:font-semibold [&_h6]:font-semibold
      [&_hr]:border-slate-600 [&_li]:pl-1 [&_ol]:list-decimal [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:pl-6
      [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-slate-950 [&_pre]:p-3
      [&_table]:w-full [&_table]:border-collapse [&_td]:border [&_td]:border-slate-600 [&_td]:p-2
      [&_th]:border [&_th]:border-slate-600 [&_th]:bg-slate-800 [&_th]:p-2 [&_th]:text-left">
      <Markdown
        skipHtml
        remarkPlugins={[gfm]}
        rehypePlugins={[sanitize]}
        disallowedElements={['img']}
        urlTransform={url => /^(https?:\/\/|mailto:)/i.test(url) ? url : ''}
        components={{
          a: ({ href, children }) => href ? <a href={href}>{children}</a> : <span>{children}</span>,
          table: ({ children }) => <div className="overflow-x-auto rounded-md focus-visible:outline-indigo-300" tabIndex={0} role="region" aria-label="Document table"><table>{children}</table></div>,
          pre: ({ children }) => <pre tabIndex={0} aria-label="Code block" className="focus-visible:outline-indigo-300">{children}</pre>,
        }}
      >{source}</Markdown>
    </div>
  )
}
