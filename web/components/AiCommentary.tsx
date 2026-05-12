import { type ExplanationRow, cleanVerdict } from "@/lib/explanation";

type Props = {
  explanation: ExplanationRow | null;
};

function Section({
  heading,
  items,
}: {
  heading: string;
  items: string[];
}) {
  if (items.length === 0) return null;
  return (
    <div>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-zinc-500">
        {heading}
      </h3>
      <ul className="space-y-1.5 text-sm text-zinc-700">
        {items.map((item, i) => (
          <li key={i} className="flex gap-2">
            <span className="mt-1.5 inline-block h-1 w-1 shrink-0 rounded-full bg-zinc-400" />
            <span>{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function AiCommentary({ explanation }: Props) {
  if (!explanation) {
    return (
      <section className="mt-6 rounded-md border border-dashed border-zinc-200 p-4 text-sm text-zinc-500">
        Commentary will appear once the LLM finishes its first pass on this
        fit. Re-run the page if it doesn&apos;t show up shortly.
      </section>
    );
  }

  const { output, llm_model, prompt_version, facts_version, generated_at } =
    explanation;

  const generatedDate = new Date(generated_at).toISOString().slice(0, 10);

  return (
    <section className="mt-8 border-t border-zinc-200 pt-5">
      <header className="mb-4 flex items-baseline justify-between gap-4">
        <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-700">
          Commentary
        </h2>
        <span className="text-xs text-zinc-400">
          Auto-generated · {llm_model} · prompt v{prompt_version} · facts v
          {facts_version} · {generatedDate}
        </span>
      </header>
      <p className="mb-6 text-base leading-relaxed text-zinc-800">
        {cleanVerdict(output.verdict_sentence)}
      </p>
      <div className="grid gap-6 md:grid-cols-3">
        <Section heading="Strengths" items={output.strengths} />
        <Section heading="Risks" items={output.risks} />
        <Section heading="When this breaks" items={output.when_this_breaks} />
      </div>
    </section>
  );
}
