package market;

import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.Job;
import org.springframework.batch.core.Step;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.tasklet.Tasklet;
import org.springframework.transaction.PlatformTransactionManager;

public class PriceFlow {
    @Bean
    public Job rebuild(JobRepository repo, Step first) {
        return new JobBuilder("rebuildQuotes", repo).start(first).build();
    }

    @Bean
    public Step expire(JobRepository repo, Tasklet action, PlatformTransactionManager tx) {
        return new StepBuilder("expireOldRates", repo).tasklet(action, tx).build();
    }
}
