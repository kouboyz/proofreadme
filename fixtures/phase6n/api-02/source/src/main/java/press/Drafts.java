package press;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/drafts")
public interface Drafts {
    @PostMapping void open();
    @PatchMapping("/{draft}") void amend();
    @PutMapping("/{draft}") void replace();
    @DeleteMapping("/{draft}") void discard();
    @PutMapping("/{draft}/editor") void assign();
    @PostMapping("/{draft}/footnotes") void addFootnote();
    @PutMapping("/{draft}/title") void rename();
}
