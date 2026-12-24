package storm;

import org.springframework.web.bind.annotation.GetMapping;

public interface Warnings {
    @GetMapping("/warnings") String list();
}
