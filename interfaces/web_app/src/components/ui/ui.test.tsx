import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Button, DataTable, Dialog, ErrorState, StatusBadge, Tabs } from "./index";
import { ApiError } from "@/lib/api";

describe("design system", () => {
  it("disables a busy button and marks it busy", () => {
    render(<Button busy>Save</Button>);
    const button = screen.getByRole("button", { name: "Save" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
  });

  it("dialog closes with Escape and returns focus to the trigger", async () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>Open</button>
          <Dialog open={open} onClose={() => setOpen(false)} title="Confirm">
            <input aria-label="Reason" data-autofocus />
          </Dialog>
        </>
      );
    }
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole("button", { name: "Open" });
    await user.click(trigger);
    expect(screen.getByRole("dialog", { name: "Confirm" })).toBeInTheDocument();
    expect(screen.getByLabelText("Reason")).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("tabs support arrow-key navigation", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<Tabs label="Views" value="a" onChange={onChange} tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} />);
    screen.getByRole("tab", { name: "A" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
  });

  it("table shows loading, empty and error states", () => {
    const columns = [{ key: "n", header: "Name", cell: (r: { n: string }) => r.n }];
    const { rerender } = render(<DataTable caption="t" columns={columns} rows={undefined} loading rowKey={(r) => r.n} />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    rerender(<DataTable caption="t" columns={columns} rows={[]} rowKey={(r) => r.n} empty={<p>Nothing yet</p>} />);
    expect(screen.getByText("Nothing yet")).toBeInTheDocument();
    rerender(<DataTable caption="t" columns={columns} rows={[]} rowKey={(r) => r.n} error={new ApiError(503, "unavailable", "no active model")} />);
    expect(screen.getByRole("alert")).toHaveTextContent("no active model");
  });

  it("error state explains and offers retry", async () => {
    const retry = vi.fn();
    render(<ErrorState error={new ApiError(0, "network", "x")} onRetry={retry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("could not be reached");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("status badges use words, not colour alone", () => {
    render(<StatusBadge status="submitted" />);
    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
  });
});

describe("Dialog focus (review H4)", () => {
  it("keeps focus in the field being typed in when the parent re-renders", async () => {
    const user = userEvent.setup();
    function Host() {
      const [text, setText] = useState("");
      // a new onClose function on every render, as most callers pass one
      return (
        <Dialog open onClose={() => setText("")} title="Edit">
          <input aria-label="first" />
          <input aria-label="second" value={text} onChange={(e) => setText(e.target.value)} />
        </Dialog>
      );
    }
    render(<Host />);
    const second = screen.getByLabelText("second");
    await user.click(second);
    await user.type(second, "abc");
    expect(second).toHaveValue("abc");
    expect(document.activeElement).toBe(second);
  });
});
