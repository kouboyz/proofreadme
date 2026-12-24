package exam;

import org.springframework.web.bind.annotation.*;

public interface Results {
    @GetMapping("/results/{id}") String result();
    @PostMapping("/results/{id}/appeals") void appeal();
    @PatchMapping("/results/{id}/visibility") void hide();
}
