package freight;

import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.Job;
import org.springframework.batch.core.Step;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.repository.JobRepository;

public class DispatchPlan {
    @Bean
    public Job shipping(JobRepository repo, Step first) {
        return new JobBuilder("dispatchCrates", repo).start(first).build();
    }
}
