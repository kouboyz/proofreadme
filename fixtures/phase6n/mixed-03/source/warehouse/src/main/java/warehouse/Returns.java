package warehouse;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/orders/{id}")
public interface Returns {
    @GetMapping String inspect();
    @PutMapping("/box") void repack();
    @PostMapping("/returns") void acceptReturn();
}
