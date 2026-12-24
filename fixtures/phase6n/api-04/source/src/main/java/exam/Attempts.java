package exam;

import org.springframework.web.bind.annotation.*;

public interface Attempts {
    @PostMapping("/attempts") void start();
    @PutMapping("/attempts/{id}/answers/{item}") void answer();
    @PostMapping("/attempts/{id}/submit") void finish();
}
