package census;

import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.step.Step;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.tasklet.Tasklet;
import org.springframework.transaction.PlatformTransactionManager;

public class SurveyFlow {
    @Bean
    public Job publishCensus(JobRepository store, Step first) {
        return new JobBuilder(store).start(first).build();
    }
    @Bean
    public Step redactNames(JobRepository store, Tasklet action, PlatformTransactionManager tx) {
        return new StepBuilder(store).tasklet(action, tx).build();
    }
}
