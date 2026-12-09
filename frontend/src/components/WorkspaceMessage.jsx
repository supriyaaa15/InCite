import WorkspaceMarkdown from "./WorkspaceMarkdown";
import { Button } from "./ui";

export default function WorkspaceMessage({ message, replyNumber, selected, onShowSources, onChooseFollowUp, canSend }) {
  const assistant = message.role === "assistant";
  const failed = message.confidence === "error";
  const insufficient = message.confidence === "none";
  const sources = assistant && !failed ? message.citations?.length ?? 0 : 0;
  return (
    <article className={`research-message research-message--${message.role}`} aria-label={assistant ? `InCite reply ${replyNumber}` : "Your message"}>
      {assistant ? (
        <>
          {failed && <p className="research-answer-notice" role="status">Answer unavailable</p>}
          {failed && message.requestId && <p className="research-answer-notice">Request reference: {message.requestId}</p>}
          {insufficient && <p className="research-answer-notice">Insufficient document evidence</p>}
          <div className="markdown-body"><WorkspaceMarkdown omitAnswerLabel>{message.content}</WorkspaceMarkdown></div>
          {message.source_attribution_unavailable && <p className="research-attribution-notice">Source attribution unavailable</p>}
        </>
      ) : <p className="research-user-content">{message.content}</p>}

      {(failed || insufficient) && message.reasoning && <p className="chat-reasoning">{message.reasoning}</p>}

      {assistant && Boolean(message.recommended_documents?.length) && (
        <section className="recommendations-section" aria-label="Document recommendations">
          <h3 className="recommendations-label">Document recommendations</h3>
          <div className="recommendation-cards">
            {message.recommended_documents.map((item, index) => (
              <div className="recommendation-card" key={index}>
                <div className="recommendation-card-header">
                  <span className="recommendation-rank">#{item.rank}</span>
                  <span className="recommendation-doc-name">{item.document_name}</span>
                </div>
                <div className="recommendation-label">{item.suitability_label}</div>
                <p className="recommendation-reason">{item.reason}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {assistant && Boolean(message.comparison_sections?.length) && (
        <section className="comparison-section" aria-label="Comparison">
          <h3 className="comparison-label">Comparison</h3>
          {message.comparison_sections.map((item, index) => (
            <div className="comparison-block" key={index}>
              <div className="comparison-block-title">{item.title}</div>
              <div className="comparison-block-content markdown-body"><WorkspaceMarkdown>{item.content}</WorkspaceMarkdown></div>
            </div>
          ))}
        </section>
      )}

      {(sources > 0 || failed) && (
        <Button className={selected ? "research-source-trigger is-selected" : "research-source-trigger"}
          aria-label={failed ? `Show source status for reply ${replyNumber}`
            : `Show ${sources} ${sources === 1 ? "source" : "sources"} for reply ${replyNumber}`}
          aria-current={selected ? "true" : undefined} onClick={onShowSources}>
          {failed ? "No sources" : `${sources} ${sources === 1 ? "source" : "sources"}`} <span aria-hidden="true">↗</span>
        </Button>
      )}

      {assistant && !message.is_conversational && !failed && !insufficient && Boolean(message.follow_up_questions?.length) && (
        <section className="research-follow-ups" aria-label="Explore further">
          <h3>Explore further</h3>
          <ul>
            {message.follow_up_questions.map((question, index) => (
              <li key={index}>
                <Button className="research-follow-up" disabled={!canSend} onClick={() => onChooseFollowUp(question.trim())}>
                  <span>{question}</span>
                  <span aria-hidden="true">↗</span>
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
