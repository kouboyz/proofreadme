package demo.jobs;

import demo.core.Account;
import org.springframework.batch.core.Job;
import org.springframework.batch.core.Step;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.repeat.RepeatStatus;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.transaction.PlatformTransactionManager;

@Configuration
public class Reconcile {
    @Bean
    public Job reconcile(JobRepository repository, Step check) {
        return new JobBuilder("reconcileAccounts", repository).start(check).build();
    }

    @Bean
    public Step check(JobRepository repository, PlatformTransactionManager tx) {
        return new StepBuilder("checkAccount", repository)
            .tasklet((contribution, context) -> {
                Account account = new Account(1L);
                return RepeatStatus.FINISHED;
            }, tx).build();
    }
}
