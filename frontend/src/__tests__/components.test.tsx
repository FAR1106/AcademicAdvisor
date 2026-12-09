import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { ArchitectureCards } from "@/components/ArchitectureCards";
import { ChatMessageView } from "@/components/ChatMessageView";
import { RichText } from "@/components/RichText";
import type { Architecture } from "@/types";

const arch = (key: Architecture["key"], available: boolean): Architecture => ({
  key, label: key, description: `${key} description`, available, unavailable_reason: available ? null : "No LoRA adapter has been trained",
  model: "qwen3:4b", base_model: "qwen3:4b", uses_retrieval: key === "rag" || key === "hybrid", uses_adapter: key === "lora" || key === "hybrid",
  retrieval_top_k: 4, dataset_version_number: 1, adapter_version_number: null, adapter_freshness: null, adapter_trained_dataset_version_number: null,
});

describe("ArchitectureCards", () => {
  it("selects available architectures and blocks unavailable ones", async () => {
    const onChange = vi.fn();
    render(<ArchitectureCards architectures={[arch("prompt_only", true), arch("rag", true), arch("lora", false), arch("hybrid", false)]} value="rag" onChange={onChange} />);
    expect(screen.getByRole("radio", { name: /rag/ })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(screen.getByRole("radio", { name: /prompt_only/ }));
    expect(onChange).toHaveBeenCalledWith("prompt_only");
    expect(screen.getByRole("radio", { name: /lora/ })).toBeDisabled();
    expect(screen.getAllByText("No LoRA adapter has been trained")).toHaveLength(2);
  });
});

describe("ChatMessageView", () => {
  it("shows an error instead of an answer when generation failed", () => {
    render(<MemoryRouter><ChatMessageView prerequisitePath="/app/prerequisites"
      message={{ id: 1, role: "assistant", content: "", architecture: "rag", error: "Cannot reach the Ollama service." }} /></MemoryRouter>);
    expect(screen.getByRole("alert")).toHaveTextContent("No answer was generated");
    expect(screen.getByRole("alert")).toHaveTextContent("Cannot reach the Ollama service.");
  });

  it("shows sources and response time, without token statistics", () => {
    render(<MemoryRouter><ChatMessageView prerequisitePath="/app/prerequisites" message={{
      id: 2, role: "assistant", content: "CS 225 requires **CS 125**.", architecture: "rag", model_name: "qwen3:4b",
      sources: [{ course_code: "CS 225", title: "Data Structures", match: "exact", similarity: null, source_record: "row 5" }],
      timings: { total_ms: 12500, ttft_ms: 9100, retrieval_ms: 40, embedding_ms: 60, tokens_per_second: 15.2 },
    }} /></MemoryRouter>);
    expect(screen.getByText("CS 125").tagName).toBe("STRONG");
    expect(screen.getByRole("link", { name: /CS 225/ })).toHaveAttribute("href", "/app/prerequisites/CS%20225");
    expect(screen.getByText("Answered in 12.5 s")).toBeInTheDocument();
    // token statistics and internal model names are not shown to students
    expect(screen.queryByText(/tok\/s|First token|qwen3/)).toBeNull();
  });
});

describe("RichText", () => {
  it("renders lists and never injects HTML", () => {
    const { container } = render(<RichText text={"Options:\n- CS 125\n- ECE 220\n<script>alert(1)</script>"} />);
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelector("script")).toBeNull();
  });
});
