package maps;

import org.springframework.context.annotation.Bean;
import org.springframework.batch.core.job.Job;
import org.springframework.batch.core.job.builder.JobBuilder;
import org.springframework.batch.core.repository.JobRepository;
import org.springframework.batch.core.step.Step;
import org.springframework.batch.core.step.builder.StepBuilder;
import org.springframework.batch.core.step.tasklet.Tasklet;
import org.springframework.transaction.PlatformTransactionManager;

public class TileFlow {
    @Bean
    public Job releaseTiles(JobRepository repo, Step first) {
        return new JobBuilder(repo).start(first).build();
    }

    @Bean
    public Step checkBoundaries(JobRepository repo, Tasklet check, PlatformTransactionManager tx) {
        return new StepBuilder(repo).tasklet(check, tx).build();
    }

    @Bean
    public Step mergeDuplicates(JobRepository repo, Tasklet merge, PlatformTransactionManager tx) {
        return new StepBuilder(repo).tasklet(merge, tx).build();
    }

    @Bean
    public Step publishAtlas(JobRepository repo, Tasklet print, PlatformTransactionManager tx) {
        return new StepBuilder(repo).tasklet(print, tx).build();
    }
}
