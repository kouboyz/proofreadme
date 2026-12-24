package press;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/editions")
public interface Editions {
    @PostMapping void publish();
    @DeleteMapping("/{edition}") void withdraw();
    @PostMapping("/{edition}/errata") void correct();
}
