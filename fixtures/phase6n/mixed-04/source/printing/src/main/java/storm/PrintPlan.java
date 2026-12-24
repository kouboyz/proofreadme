package storm;

import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.Step;

public class PrintPlan {
    @Bean
    public Job printBulletin(JobRepository repo, Step first) {
        return new JobBuilder(repo).start(first).build();
    }
}
