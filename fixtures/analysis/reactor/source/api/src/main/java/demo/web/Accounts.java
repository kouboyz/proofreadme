package demo.web;

import demo.core.Account;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/accounts")
public class Accounts {
    @GetMapping(path = "/{id}")
    public Account find(@PathVariable("id") long id) {
        return new Account(id);
    }
}
